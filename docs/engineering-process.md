# Nodewerk engineering process — proposed

> **NW-40 design draft for independent review. Not in force.** Until this
> process is accepted explicitly by the project owner and merged, follow
> [the existing repository instructions](../AGENTS.md). Do not use this draft
> to stop already authorized work, add gates, or change merge authority.

Start with [the practical playbook](engineering-playbook.md). The [audit](engineering-audit.md)
explains *why* these controls are proposed; the [inventory](engineering-inventory.md)
records their historical evidence, not new requirements.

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
  nor adds CI jobs. Historical exact reference-package evidence stays pinned.

## Classify the work

The coordinator chooses a route before work starts and records the reason.
Apply the highest risk that the actual change introduces, not the biggest
risk mentioned in the issue.

| Route | Trigger | Evidence and coordination |
| --- | --- | --- |
| **Light** | A typo, explanatory clarification, or other reversible change with no executable behavior, contract, normative policy, source authority or evidence requirement change. | Brief goal and non-goal; inspect the exact diff, relevant local check and existing applicable CI. No independent design phase, new harness, native build or hardware test unless the scope changes. |
| **Standard** | A localized fix, ordinary authored scene, or bounded enhancement using existing interfaces, with understood failure and compatibility boundaries. | One focused repro/baseline or representative scene plus positive and negative checks as applicable; one small design/acceptance note, existing route, exact-head review. Escalate if reproduction exposes shared behavior or a reliable fix changes a contract. |
| **High** | Engine architecture or operators, shared source authority, cross-platform numeric/serialization behavior, concurrency or resource or clock policy, security, CI/release/ownership changes, systemic repeated failures, or governance. | Before full implementation: a reproducible representative trace (or explicitly incomplete investigation), alternatives, affected consumers and independent Astra and Sol design review on that proposal. Resolve material findings. A minimal isolated repro, measurement or reversible design spike may precede the review, but is not the implementation. |

All merge routes retain two independent designated model approvals for the
same exact final published revision and green applicable CI. Design approval
does not count as final code/document approval. Separate physical or owner
acceptance is required when the authorized claim or issue makes it a gate,
not merely because a change is high-risk.

## Lifecycle and exit evidence

| Step | Accountable role | Minimum output to proceed |
| --- | --- | --- |
| **1. Intake** | Coordinator; owner decides material scope | Goal, exclusions, risk route, compatibility and acceptance claims; dependencies/current main; what is intentionally unchanged. Distinguish a verified defect, necessary reusable capability, and discretionary product/art improvement. |
| **2. Investigate** | Author | Pin a failing or comparison source, consumer and smallest trace with an honest boundary. Show expected versus actual; mark unknown cause or missing evidence. Scan analogous consumers for the same failure class before treating a symptom as isolated. |
| **3. Design** | Author; independent Astra and Sol for high risk | Compare the stock route and the smallest reusable change. Describe source authority, compatibility/fallback, wire versus runtime semantics, resource/cost impact, negative coverage and exit criteria. Capture both independent design verdicts and how material objections were resolved before full high-risk implementation. |
| **4. Implement** | Author | Use the standard editable source/compile path; preserve other route behavior and already approved content. Verify working/index bytes and scope, and publish the commit and English checkpoint in the PR before review. No review of unpublished local changes counts. |
| **5. Review and repair** | Two independent reviewers; author owns repairs | Each reviewer records exact head/scope, elapsed work, evidence, P1/P2 or approval, and untested claims. Review system interfaces, affected neighboring paths, negative coverage and artifact meaning, not only edited lines. Publish repairs first; any new head resets approvals for merge. |
| **6. Validate** | Author and coordinator; owner/physical operator as needed | Observe actual applicable successful jobs; bind the correct head and tested merge/tree, toolchain, inputs, run+attempt and artifact/receipt. Separate functional, parity, performance and artistic evidence. Obtain exact physical or owner acceptance only where needed. |
| **7. Integrate and close** | Coordinator; owner holds authority | Verify current base/head, effective authorizations, required exact evidence and requested state immediately before action. Use normal integration, verify main and issue state afterwards, and record residual risks and pending acceptance. “Leave open” is not merge permission. Record any authorized [task-specific deferral](#task-specific-acceptance-exceptions). |

Roles may be assigned to people or designated models. A coordinator cannot
count the author's own review as one of the two independent verdicts. If a
named reviewer or build environment is unavailable, state which exit cannot
be met and resume or arrange an authorized replacement; don't silently
substitute a weaker evidence class. Existing scoped authority to implement
or merge a qualified support dependency need not be re-confirmed at every
small fix. It does not cover material product expansion, unresolved rights,
or a principal PR when the owner reserved acceptance. Log discretionary
choices as such. Only the owner can adopt this process.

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
2. **Second instance of a failure class:** before the next symptom patch,
   open a class-level sweep in the same PR/design record. List producers,
   managed representations, readers, rounding/ordering decisions and adjacent
   negative controls; explicitly bound the supported surface. The next
   publication should cover the failing family, not just another example.
   If a bounded correction cannot be qualified, narrow an opt-in domain with
   an explicit diagnosis, leave the feature off, or escalate product impact.
   No artificial complexity cap or silent data coercion.
3. **Scope or quality changes:** distinguish a missing general capability
   from art direction or a performance experiment. First compare a concrete
   scene through the existing route. Keep the approved baseline; choose the
   smallest necessary authorized support task or seek a material-scope
   decision with the trade-off and a proposed stop criterion. A disliked
   look, worse sound or slower opt-in can be a valid decision not to ship.
4. **Access blocker:** separate an actual tool or platform denial from a
   repository preflight rule and from a missing observation. Preserve the
   sanitized operation/path/error and required actor. Do not retry by
   circumventing security, access controls or required checks. Continue
   unaffected authorized work and ask only for a real permission/decision.

Use one short receipt for each phase that actually changes a decision.
Process maintenance belongs in the same evidence discipline: note where a
control detected a real defect, cost needless work, or failed to resolve
ownership, and propose the smallest update. Changing normative governance
requires explicit owner adoption; neither a retrospective finding nor this
draft authorizes a follow-up issue or implementation.
