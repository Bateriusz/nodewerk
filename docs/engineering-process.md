# Nodewerk engineering process

This document sets the engineering requirements for the roles in
[AGENTS.md](../AGENTS.md). It governs engineering work, not creative production
or art direction. The [playbook](engineering-playbook.md) illustrates how to
apply it. The [historical audit](engineering-audit.md) and
[inventory](engineering-inventory.md) explain the evidence behind the process;
they do not set requirements.

## Adoption and applicability

All Nodewerk coordinators, authors and reviewers must follow the applicable
requirements for their roles and risk route. The process takes effect when
the project owner explicitly accepts the final adoption revision and it is
merged to `main`. The same applies to a governance amendment: it requires
explicit owner acceptance and integration authorization for the final
revision after its independent final reviews and applicable green CI. Design
acceptance, implementation readiness and standing engineering authority do
not adopt it. No separate engineering-process activation is required.
Until both owner acceptance and integration are complete, the requirements
already on `main` govern.

Adoption does not replace authority for later task scope or merge decisions,
command or repository permissions, independent review, or the existing
technical and validation contracts. When changing this process, final
exact-head reviewers check that role obligations, precedence and activation
remain consistent across the entry points.

## Precedence and boundaries

Owner authorization sets the product intent and allowed scope. Repository
invariants and applicable technical contracts are not waived by a task
description, a green check, an old example, a reviewer, or this process.
Where versions or commands disagree, identify the pinned implementation,
schema and consuming tests; resolve the disagreement explicitly, rather
than picking whichever procedure is easiest. Don't let a historical decision
silently become a requirement on a new path.

- [ADR 0001](architecture/0001-three-product-architecture.md) and
  [ADR 0006](architecture/0006-nw02-typed-graph-semantics.md) own the Studio,
  compiler and player split and the typed graph contract. Preserve editability
  and standard export; prefer reusable engine behavior over demo-specific
  runtime forks. Treat [Studio child authority](nw08-studio-authoring-editor.md)
  and the [whole-film and legacy export paths](whole-film-export.md) separately.
- [ADR 0002](architecture/0002-platform-and-d3d12-baseline.md) owns the Common
  capability floor. Preserve supported RTX 40xx and 50xx execution, and define
  capability checks, opt-in and fail-closed/fallback behavior per optional path.
  An SDK, GPU brand or faster authoring compile isn't proof of faster playback.
- The [graph](nwgraph-format-v1.md) and [package](nwp-format-v1.md) contracts,
  [clock policy](physical-audio-cues.md) and
  [ADR 0009](architecture/0009-validation-and-evidence-lifecycle.md) own
  representation, exact evidence provenance, and meaningful measurement. Keep
  procedural audio and its authoritative presentation clock independent of
  visual action-time changes. Distinguish representability/liveness budgets
  from invented limits on production size, duration or art.
- The [CI design contract](ci/design-contract.md), [preflight](ci/preflight.md),
  [routing](ci-routing.md) and [ADR 0011](architecture/0011-product-ci.md) own
  actual job responsibility, coverage and delivery. The
  [physical validation playbook](physical-validation-playbook.md) owns
  trustworthy hardware handoff. This process neither overrides those policies
  nor adds CI jobs. These contracts govern engine-only hosted integration,
  explicit demo qualification, adaptive allocation, scheduling, shared builds
  and deadline/diagnostic policy. Historical exact reference-package evidence
  stays pinned.

## Classify the work

The coordinator chooses a route before work starts and records the reason.
Apply the highest risk that the actual change introduces, not the biggest
risk mentioned in the issue.

| Route | Trigger | Evidence and coordination |
| --- | --- | --- |
| **Light** | A typo, explanatory clarification, or other reversible change with no executable behavior, contract, normative policy, source authority or evidence requirement change. | Brief goal and non-goal; inspect the exact diff, relevant local check and existing applicable CI. No independent design phase, new harness, native build or hardware test unless the scope changes. |
| **Standard** | A localized fix, ordinary authored scene, or bounded enhancement using existing interfaces, with understood failure and compatibility boundaries. | One focused repro/baseline or representative scene plus positive and negative checks as applicable; one small design/acceptance note, existing route, exact-head review. Escalate if reproduction exposes shared behavior or a reliable fix changes a contract. |
| **High** | Engine architecture or operators, shared source authority, cross-platform numeric/serialization behavior, concurrency or resource or clock policy, security, CI/release/ownership changes, systemic repeated failures, or governance. | Before full implementation: a reproducible representative trace (or explicitly incomplete investigation), alternatives, affected consumers, independent Astra and Sol design review, and a recorded coordinator readiness decision. Resolve material findings. A minimal isolated repro, measurement or reversible design spike may precede the review, but is not the implementation. |

All merge routes retain two independent designated model approvals for the
same exact final published revision and green applicable CI. Design approval
does not count as final code/document approval. Separate physical or owner
acceptance is required when the authorized claim or issue makes it a gate,
not merely because a change is high-risk.

## Lifecycle and exit evidence

| Step | Accountable role | Minimum output to proceed |
| --- | --- | --- |
| **1. Intake** | Coordinator; owner decides material scope | Goal, exclusions, risk route, compatibility and acceptance claims; dependencies/current main; what is intentionally unchanged. Distinguish a verified defect, necessary reusable capability, and discretionary product or creative request. For a relevant recurrence, link known prior or parallel manifestations. |
| **2. Investigate** | Author | Pin a failing or comparison source, consumer and smallest trace with an honest boundary. Show expected versus actual; mark unknown cause or missing evidence. Consult relevant audit, RCA/design and contract records and check analogous consumers before treating a symptom as isolated. Count recurrence across work boundaries. |
| **3. Design** | Author; independent Astra and Sol for high risk; coordinator owns readiness | Compare the stock route and the smallest reusable change. Describe source authority, compatibility/fallback, wire versus runtime semantics, resource/cost impact, negative coverage and exit criteria. For CI-facing validation, record the proportionate dependency/resource/reuse analysis and retained serialization under the CI contract. For high risk, capture both independent verdicts and resolved material objections; record the coordinator’s readiness decision before delegating full implementation. |
| **4. Implement** | Author publishes; coordinator verifies | Use the standard editable source/compile path and preserve other routes and approved content. Verify scope and working/index bytes. [Publish the first coherent increment as a Draft PR](#publishing-implementation) and continue there. No review of unpublished local changes counts. |
| **5. Review and repair** | Two independent reviewers; author owns repairs | Each reviewer records exact head/scope, elapsed work, evidence, P1/P2 or approval, and untested claims. Review system interfaces, affected neighboring paths, negative coverage and artifact meaning, not only edited lines. For CI-facing changes, review avoidable serialization, duplication, resource allocation, isolation and actual evidence under the CI contract. Material unresolved findings block approval. Publish repairs first; any new head resets approvals for merge. |
| **6. Validate** | Author and coordinator; owner/physical operator as needed | Observe actual applicable successful jobs; bind the correct head and tested merge/tree, toolchain, inputs, run+attempt and artifact/receipt. Separate functional, parity, performance and artistic evidence. Obtain exact physical or owner acceptance only where needed. |
| **7. Integrate and close** | Coordinator; owner holds authority | Verify and record the [integration decision](#integration-and-disposition) before action. Verify resulting main and issue disposition afterwards. |

Roles may be assigned to people or designated models. A coordinator cannot
count the author's own review as one of the two independent verdicts. If a
named reviewer or build environment is unavailable, state which exit cannot
be met and resume or arrange an authorized replacement; don't silently
substitute a weaker evidence class. Existing scoped authority to implement
or merge a qualified support dependency need not be re-confirmed at every
small fix. It does not cover material product expansion, unresolved rights,
or a principal PR when the owner reserved acceptance. Log discretionary
choices as such. Only the owner can adopt this process.

### Coordinator continuity

Dot normally coordinates. An owner-authorized ChatGPT conversation model or
another owner-authorized coordinator may resume the same work, even after an
abrupt interruption without a handoff. Reconstruct the applicable process on
current `main`, the issue's scope and latest decision, the actual PR and its
head/base, and the linked reviews, CI/artifact evidence, authority and
outstanding findings. Use these records to identify the next authorized
action. Verify uncertain or stale evidence against its actual scope and
identity rather than treating an old status or recollection as current fact.

A coordinator change does not transfer permissions, reset applicable
evidence, change independent roles, or require a handoff ceremony, repeat
review or additional CI. A model, session, subscription quota, delegation
mechanism or particular tool is not a prerequisite to the role. If an
operation or designated role is unavailable, state the affected exit, missing
capability and actor needed; continue unaffected authorized work. Do not
substitute for an independent reviewer, manufacture a verdict or bypass an
access or qualification requirement.

### Integration and disposition

Immediately before integrating, verify current head and base, applicable
tested merge/tree, both independent final reviews on that exact head,
required CI run and attempt, claim-specific artifact or acceptance evidence,
unresolved findings and the effective explicit owner authorization and its
conditions. Reviewers and the coordinator use the ordinary PR diff and
prospective merge tree to confirm temporary focused-only paths and unintended
shared CI changes are absent, reusable regression tests remain, and the
final head has fresh applicable evidence. Shared infrastructure work is
reviewed under the existing High-risk route. No additional approval register,
required status or workflow is introduced for this purpose. Record the
decision in the existing PR Conversation using links to existing evidence,
not a second registry or approval. A Conversation
comment or a GitHub review envelope can document an independent disposition;
the author's own review, design-only or scoped diagnostic approval and a
status request cannot supply a missing final verdict or merge authority.

Link the owner decision when it can be shared. For a verified decision
given privately, record the owner role, exact candidate or authorized scope,
allowed action and conditions in a sanitized coordinator attestation. This
documents existing authority; it does not confer authority or change access.
If scope or conditions cannot be established, verify the missing point
through an authorized route before acting. “Leave open” is not merge
permission. Preserve any applicable [task-specific deferral](#task-specific-acceptance-exceptions).

Use the normal integration path, then verify and record resulting `main`,
actual issue state and any residual acceptance or work. Do not mark an
unverified action or condition complete.

### Publishing implementation

As soon as the first coherent, substantive, authorized implementation increment
exists, the author must commit it to the task branch, publish it, and immediately
open a Draft PR linked to the issue. This applies to code and to documentation,
including a change that fits in one commit. Keep applicable prepublication
checks. Do not wait for the rest of the implementation, tests, CI, validation,
final review, or another task. The coordinator verifies the actual PR link,
published head and inspectable diff, including for delegated work.

Publish independent tasks separately. Link a genuine shared prerequisite to
its own issue or PR, identify what depends on it, and continue unaffected work.
Before meaningful publication or qualification where parallel changes can
affect the result, check the current base, relevant dependencies, affected
consumers and authored-input closure. Compare the actual PR-head inputs and
the tested merge where the technical contract distinguishes them. Reconcile
only material differences; do not blanket-rebase or rerun unaffected drafts.
Keep valid review evidence on its exact head; reuse CI/artifact evidence only
where its tested tree, inputs, scope and required checks remain applicable.

If there is no PR yet, report which applies: investigation or design is in
progress; there is no coherent implementation yet; or publication is blocked.
State the next action. If a branch was published but PR creation failed, report
the verified branch and the actual blocker, not a PR. Follow the existing
[escalation rules](#stop-narrow-or-escalate). Never publish an empty,
placeholder-only, unsafe or unauthorized change to show activity. A reversible
High design spike is not full implementation and does not bypass readiness.

Push later meaningful commits to the same PR. Use concise English PR
checkpoints for the exact published head, delivered scope, remaining work,
validation status and any blocker. Keep implementation discussion, code review,
repairs, tests and validation evidence in the PR. Reserve issue comments for
scope and design decisions, required investigation or design review, dependencies,
real blockers and links to PRs. Published code or documentation demonstrates
implementation progress; comments, analyses and completed delegations do not.

A draft makes work inspectable, not ready, approved, validated or authorized
to merge. Mark it ready for review once the intended implementation is
complete and the existing review-entry conditions are met. Pending or failed
CI does not delay opening the draft or become a pass. Under the
[CI cadence](#development-and-qualification-cadence), that explicit transition
requests comprehensive PR integration. Do not launch a full run merely to
report progress.
All existing design, review, validation, adoption and merge gates still apply.

### Development and qualification cadence

The [CI responsibility matrix](ci-routing.md) separates fast editing feedback,
engine integration, demo reproduction, shipping and physical acceptance.
Ordinary PR updates run **PR Build** for compiler, player and Studio.
Start each PR from the clean shared focused dispatcher on current main.
Use existing manual focused tests for the current increment; selectors and
exact source are evidence, not a reason to create a per-task workflow.
The author classifies temporary proof machinery, reusable regression tests
and shared infrastructure per the
[focused lifecycle](ci/design-contract.md#disposable-focused-test-lifecycle-nw-56).
Remove disposable paths before final qualification, retain reusable tests and
exact attempt evidence, and request fresh applicable checks after cleanup.
The coordinator confirms the clean prospective merge tree and existing
ci-verdict as part of ordinary final review and integration; an owner-authorized
exception to intermediate review does not constitute final acceptance.

The coordinator requests integration by an explicit draft-to-**Ready for
review** transition. Only the exact synthetic-merge **ci-verdict** qualifies
that PR. A PR opened directly as ready still needs the transition. A relevant
head/base change requires fresh qualification. Labels never trigger integration;
manual/scheduled results, diagnostics, a fast build and performance reports
cannot replace it. Verify exact head/base/tested merge/tree/run/attempt before
integration. Candidate dispatches authenticate the current open same-repository
PR, base main, branch and full source SHA before executing code or restoring
cache; never dispatch on main and replace its checkout with PR code.

Hosted integration owns the full collected test inventory, the complete
mandatory engine complement and selected independent native/runtime and
artifact-integrity predicates. It must not exercise individual authored demo
fidelity, original-source reference comparisons, repeated full-film readbacks
or production-specific performance investigations. During demo reproduction
and requalification, use existing explicit routes, and use eligible physical
RTX evidence for visual/audio/performance claims. Retire demo-specific
qualification from ordinary CI; extract reusable positive/negative engine
predicates. New tests are mandatory unless explicitly reviewed and classified
as on-demand demo validation. The owner-approved retirement in the
[demo lifecycle](ci/design-contract.md#demo-validation-lifecycle--owner-policy)
needs no substitute hosted demo render. Moving a reusable engine obligation
still requires reviewed equivalent evidence. Do not silently drop coverage
or rewrite a prior failure.

Main Production owns the complete current-main shipping catalog and
independently verified FHD/QHD/UHD artifacts, not demo visual qualification.
An exported artifact or prepared hardware bundle does not establish hardware
acceptance. Preserve historical redelivery contracts and exact receipt identity.
Current-source explicit qualification and RTX artifact candidates obey the
same dependency, reuse, isolation and resource rules as mandatory CI.
Distinguish a profile's required evidence from its execution policy; neither
a manual trigger nor an explicit delivery profile justifies legacy execution.
Keep compatibility with genuinely older source and existing qualified
artifacts without changing their claims or receipt predicates.

Any CI-facing validation, including ordinary Standard tasks using existing
interfaces, must follow the
[CI design and change admission rule](ci/design-contract.md#ci-design-and-change-admission).
Before designing proof code, the author and coordinator inspect the current
shared mechanisms and
[focused-test reference and qualification status](ci/design-contract.md#focused-test-reference-and-qualification-status).
Record a proportionate dependency/resource/reuse analysis in the existing
design or acceptance note: actual independent operations (including within
a single test), retained serial dependencies, duplicate work and minimal
tool/setup requirements, CPU/RAM/nested link budgets, isolation, deadlines,
negative controls and evidence ownership. Apply the controlling earliest-safe
parallelism rule throughout. Ordinary independent tests using an established
route do not become High-risk solely because they run in CI.

CI architecture, workflow, ownership, scheduling, resource/evidence policy
and governance changes follow the High-risk route. The coordinator assigns
a single writer for common files and reconciles overlapping tasks within
the authorized scope and ordinary High-risk process.
No per-task workflow, copied scheduler, arbitrary dispatch command or
permanent experiment. New required jobs or independent proof arms must have
a distinct claim, justified owner/dependency and cost.

Authors complete the applicable [preflight](ci/preflight.md); reviewers
trace affected automatic and explicit current-source routes, including
reusable workflow calls, before independently assessing the real
dependency graph, avoidable serialization,
duplicate setup/build/link/test/transfer work, resource limits, isolation,
scoped deadlines and cleanup, live timings, exact selected outcomes and
artifact custody. Resolve material architecture findings before DESIGN (where
required) or FINAL approval. A green check does not by itself establish an
optimized or valid architecture. This is part of the existing review, not
another approval.

Compare actual hosted run/job/phase durations, queue-inclusive critical path,
runner-minutes, cache outcomes, CPU/RAM, worker utilization and overlap on
comparable attempts; explain confounders and residual bottlenecks. Do not
prescribe fixed execution-time goals or minimum percentage speedups.
Containment deadlines remain necessary. Diagnose first failures from existing
evidence; never raise a shipping timeout, reduce the engine predicate or rerun
unchanged red CI to hide a failure. Report build feedback, integration and
production availability separately. Static inspection is not hosted
qualification or measured speedup.
Adoption follows the [same final-revision rule](#adoption-and-applicability).

## Coordinator decision before full high-risk implementation

After independent design review, the coordinator decides whether the design is
ready to hand off. Verify the observed need and failure class; the affected
interfaces and consumers; why the proposal is general enough; stock and
narrower alternatives; compatibility; authorized scope; cost; validation by
claim; and how material objections were resolved. Record the decision, reason
and any condition in the existing design receipt:

- **Proceed:** the evidence and resolved design support the authorized full
  implementation.
- **Narrow:** restrict the proposed scope to the demonstrated need; recheck
  the resulting design with the independent reviewers if the change is material.
- **Escalate:** full implementation waits when a material objection, evidence
  gap or real authority question blocks a defensible decision. Continue
  independent investigation within the authorized scope.

This is the coordinator’s engineering judgment, not a third independent
review, an extra owner sign-off or a gate for light work. Scoped repro or a
reversible exploratory spike is still allowed before this decision.

## Task-specific acceptance exceptions

Only the project owner may explicitly waive or defer a **task-specific**
acceptance condition for a named decision, not a protected gate. No separate
signature is needed when all applicable acceptance conditions were met.
A failed or missing condition still blocks the decision unless the owner
has explicitly changed that condition. A valid exception records, in the
issue or PR, the deciding authority and link, the exact task and candidate
head (and artifact/receipt if relevant), the condition and reason, what was
actually observed, what remains unverified or must not be claimed, and what
must still pass. Say whether the condition is waived for that disposition
only, or deferred with a responsible role, deadline or reopening trigger.
If it stays a release gate, say which release decision is still blocked.

Such a decision cannot waive applicable required CI, two independent
approvals on the actual final published head, independent source/artifact
identity checks, repository invariants, or permission/security controls.
It cannot turn unrun validation into a pass. It does not carry to a later
head, artifact, task or release absent a new explicit decision and identity
check. The coordinator links the decision and checks its scope immediately
before merge or closure; a reviewer cannot supply owner authority.

## Evidence means what it says

- **Code review or static proof:** exact source reasoning; cite its scope
  and counterexamples. A compiled shader identifies emitted arithmetic, not
  observed behavior on a specific driver or physical GPU.
- **Local/reference proof:** record toolchain and exact inputs. CPU stills,
  scan traces and procedural PCM hashes do not prove native windowing,
  cadence, visual quality or audible synchronization.
- **Hosted CI and native execution:** report the job and actual lane
  (compiler, independent archive verifier, WARP or other native readback).
  Whole-film shipping evidence distinguishes the synthetic tested merge
  from the independently authenticated PR head compiled for shipment. A
  successful builder alone doesn't qualify a ZIP. Don't discard an exact
  byte mismatch as a tolerance issue merely because the EXE opens.
- **Physical/acceptance:** only a real named adapter/session and measured
  artifact can support an RTX/WASAPI/timing claim. A real Windows launch
  and natural completion answer playback, not fidelity, listening preference
  or measured frame time. Bind evidence to its own revision and authority.
  Missing, not requested, not run, failed, and not applicable are different.
  Publish sanitized links and receipts, not user data, original private media,
  absolute paths or signed artifact download URLs.

## Stop, narrow, or escalate

1. **Failed verification:** preserve the first failing operation, actual
   message/status, exact artifact/run and comparison. Diagnose from that
   evidence or a targeted reproducer before spending on broad CI again.
   Rerun unchanged only for a documented suspected transient, stating the
   distinguishing outcome; retain the failed attempt. No looping on red.
   For an owner-approved end to historical CI investigation without a cause,
   follow the [claim-transfer and stop rule](ci/design-contract.md#transferring-a-claim-or-stopping-a-historical-investigation).
2. **Second instance of a failure class:** count relevant historical and
   concurrent manifestations across tasks, components, branches and PRs. In
   intake/investigation the coordinator and author consult the relevant
   [audit findings](engineering-audit.md#findings-and-controls), prior
   RCA/design receipts and contracts; link the earlier evidence and state the
   shared invariant or uncertainty. Before another symptom patch, use the
   high-risk design route and a bounded class-level sweep: producers, live
   representations, consumers, adjacent controls and the supported boundary.
   Use the existing linked issue/PR and design record, not a duplicate
   registry. Distinct mechanisms can violate the same contract; a similar
   symptom without a shared boundary does not by itself establish recurrence.
   No exhaustive unrelated audit, speculative refactor or additional CI job.
   If the class cannot be qualified, narrow an opt-in scope with an explicit
   diagnosis, leave it off, or escalate the product impact.
3. **Changing engineering scope:** show what requirement the existing route
   cannot satisfy before proposing a reusable capability. If dependent
   authoring relies on an unproved technical capability, trace one
   representative source through editable input, ordinary export and the
   affected consumer before scaling that dependent work. Separate an authoring
   error, a stock solution and a missing reusable capability. Preserve the
   authorized baseline; choose the smallest necessary support change or
   seek a material-scope decision. A preference about appearance or sound is
   not proof of an engine defect or a reason to require a new operator.
   Request visual evidence only when needed for an assigned engineering
   acceptance question. This process does not prescribe artistic methods
   or create a creative approval gate.
4. **New native or launch boundary:** before expensive dependent validation,
   use the smallest authorized real witness of the new boundary. Match the
   relevant executable, input, launch/retirement and environment identities;
   include device/driver and bounded readback only where they support the
   claim. Use the existing [CI preflight](ci/preflight.md) and
   [physical validation contract](physical-validation-playbook.md). If the
   environment is unavailable, record the unproved claim and required actor.
   Do not add a blanket hardware test or use another evidence class as a pass.
5. **Access blocker:** separate an actual tool or platform denial from a
   repository preflight rule and from a missing observation. Preserve the
   sanitized operation/path/error and required actor. Do not retry by
   circumventing security, access controls or required checks. Continue
   unaffected authorized work and ask only for a real permission/decision.

Use one short receipt for each phase that actually changes a decision.
Process maintenance belongs in the same evidence discipline: note where a
control detected a real defect, cost needless work, or failed to resolve
ownership, and propose the smallest update. Changing normative governance
requires explicit owner adoption; neither a retrospective finding nor this
process authorizes a follow-up issue or implementation on its own.
