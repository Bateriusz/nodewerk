# Product CI routing

Before changing workflows or routing, read the [CI design contract](ci/design-contract.md)
and complete the [CI preflight checklist](ci/preflight.md).
The [workflow separation](ci/workflow-separation.md) specifies execution cadence,
source authority, evidence transfers and adoption. [ADR 0011](architecture/0011-product-ci.md)
retains the integration and historical delivery contracts.

| Purpose | Trigger | Evidence and scope |
| --- | --- | --- |
| PR Build | PR open, reopen or synchronize against main | One cached Windows build of native `nodewerkc`, `nw_procedural_image_player` and `nodewerk-studio-preview`; Python syntax/entry checks. `pr-build` establishes buildability. |
| PR Focused Tests | Manual dispatch on the exact current source branch of an open same-repository PR | Requested existing pytest paths/node IDs on Linux or Windows. Linux uses CPU-sized workers; Windows keeps its authenticated serial command and prior selector surface. Parameters are data; results identify selection and source. No bespoke per-PR workflow enters main. |
| Integration (`ci.yml`) | Explicit PR `ready_for_review`; manual and weekly regression remain available | Existing source-bound plan, complete portable inventory, selected independent native/runtime checks and `ci-verdict`. Only the PR-associated exact tested merge qualifies that PR. |
| Diagnostic Artifacts | Manual exact-source dispatch | Compiler/player/Studio diagnostics, selected fixtures, configuration and hashes; no production or physical qualification. |
| Qualification Artifacts | Manual exact-source/profile dispatch | Selected independent build and verifier routes for qualification material. A new candidate dispatch has its own identity and is not required integration. |
| RTX Artifacts | Manual exact-source/profile dispatch | Selected immutable hardware bundles with their own receipts. Creating a bundle does not run hardware or close a physical gate. |
| Production | Main update after integration | Current-main registered native demos, Cube and non-fixture release samples. Each independently verified demo download contains FHD, QHD and UHD. |
| Physical Validation | Existing explicit trusted-main opt-in | Claim-specific actual physical evidence under the physical validation playbook. |

Ordinary updates do not start comprehensive integration, delivery or production.
An unrelated label must create no `ci.yml` run or skipped `ci-verdict` check.
Select any compatible legacy `deliver:<profile>` label before the Ready for
review transition; conflicting or unknown delivery labels fail early. A PR
opened already ready needs a deliberate draft-to-ready transition. After a
repair, use that transition again for the new head/base. Missing, stale, failed
or cancelled integration stays unqualified even when `pr-build` is green.

Focused and candidate artifact workflows authenticate the open same-repository
PR, base main, selected workflow branch and exact current head before executing
candidate code or restoring its toolchain. Dispatching on main and subsequently
checking out PR code is not an allowed substitute. Keep read-only permissions,
no persisted credentials and branch cache isolation. Historical `qualified_run`
redelivery retains its original trusted-main verifier and exact run/attempt;
do not reinterpret a new generic dispatch as that historical PR record.

Use the source-bound integration product plan and **ci-verdict**, not superseded
NW-10A job names or the fast result, for integration ownership.
Unknown paths or map failures select the full active set; docs must match the explicit
non-executable allowlist. This conservative selection applies when integration
is requested; it does not turn every edit into a full run. Reusable engine and independently verified artifact integrity gates remain in
integration. Demo-specific hosted fidelity gates retire under the owner policy,
without requiring an equivalent hosted rendering substitute.
Current portable integration authenticates the complete collection, separates
explicit reviewed on-demand demo nodes, and divides its exact mandatory engine
complement among audited CPU-sized shards. The partition binds both inventories
and reasons, and requires one exact-source, same-attempt aggregate. The
[portable pytest contract](ci/design-contract.md#portable-pytest-capacity-and-qualification)
owns the capacity, evidence and historical compatibility rules.
The shared portable payload cache is never a build result.
See the current [impact map](../ci/impact-map.v1.json), [test ownership](../ci/test-ownership.v1.json)
and [reviewed node inventory](../ci/required-portable-nodes.txt) for executable details.

## NW-55 parallel native and Windows harness candidate

Status: Draft PR #221 on top of NW-53 #214; pending exact-head reviews,
preflight, hosted qualification and owner integration/adoption. The executable
candidate routing is described here; the effective main contract is unchanged
until the adoption rule in AGENTS.md is satisfied.

| Owner (current-source plan) | Dependency and responsibility |
| --- | --- |
| `windows-native-raster-base` | Selected core raster owner. Runs retained NW04/NW09/Bunt/Theta/Debris obligations; publishes an immutable reader, digest CLI and toolchain provenance for selected consumers. |
| `windows-native-start004` | Retired integration owner; explicit start004 qualification remains separate. |
| `windows-native-channels15` | Retired integration owner; explicit diagnostic evidence remains separate. |
| `windows-python-harness-a` and `windows-python-harness-b` | After plan, independent Windows runners; 23 and 12 exact Python nodes respectively from `ci/native-harness-parallel.v1.json`. |
| `windows-native-proofs` | After plan, independent residual native proof owner; remaining 10 original Python nodes including real toolchain/DXC/reader and existing skip control. |
| `ci-verdict` | Requires all selected producers/consumers, exact source/tree/plan/run/attempt and independent immutable proof validation. A passed child receipt with a failed containment guard is not a pass. |

The reusable `nw55-native-lane.yml` implements both witness consumers.
Diagnostic Artifacts uses `nw55-native-measurement` (successful Bunt required),
`nw55-start004` and `nw55-channels15` in parallel, and
`nw55-measurement-summary`; its additional trace-completeness check is not
integration or physical qualification. Current-source selector ownership is
in `tools/ci/product_plan.py`; exact historical authenticated delivery plans
without the new roles retain the prior job graph and full serial Windows
harness invocation. Linux NW-53 portable pools stay unchanged. No change to
PR Build cadence, production publication, physical obligations, or the
same-repository main-based candidate authorization boundary.

See [deadline and evidence contract](ci/design-contract.md#nw-55-parallel-native-candidate),
[observations and open gates](ci/native-phase-progress-draft.md).

## Unified adaptive CI candidate (#222)

This candidate combines the preceding portable/native improvements and adds
independent compact, native-production, Work Graphs and balanced release-sample
owners when the plan has independent responsibilities. Single-group or
historical delivery retains the original compatible route. Release-sample
shards share the exact plan; the final verifier reassembles the complete
inventory and runs the existing full independent verification.

Current-source integration does not select full or short start004, channels15,
Theta, Debris, Bunt or Stairwell production-scene observations. The previous
mandatory start004 qualification label is not a gate. The standalone
Qualification Artifacts profile and diagnostic scripts remain explicit tools,
not automatic integration or physical evidence. Generic NW-04/NW-09 runtime
contracts remain selected independently. Release samples produce and verify
ordinary archives; Bunt/Theta native-image companion archives are not required
in the current hosted plan. Historical exact-source redelivery keeps its
original receipt and validation rules.

Ordinary native and film export uses observed Windows affinity, visible CPU
rate constraints and physical/available RAM for conservative local admission
(up to four nominal Ninja slots). Unknown constraints use a single slot.
Explicit dispatch retains the existing numeric choices. This is a conservative
initial policy, not an experimentally selected optimum.

To compare budgets, dispatch Diagnostic Artifacts with the exact selected
branch SHA, its PR number (0 for current main) and `windows_benchmark=true`.
Five worker/Ninja pairs are tested twice on isolated windows-2025 jobs, using
the stock complete native export verifier. Nonadmitted pairs are recorded,
not oversubscribed. A recommendation is emitted only for complete comparable
successful evidence, and does not automatically alter production policy.
The experiment measures native offline exports, not the whole CI topology.

The non-gating `ci-performance` owner records actual elapsed time through
the final verdict, initial queue, aggregate runner-minutes, last upstream
completion and the longest jobs/stages for the same attempt. It cannot
turn a failed proof green. Review actual hosted evidence before claiming
a latency improvement.


### On-demand portable demo checks

The explicit [demo-validation inventory](../ci/demo-validation.v1.json) is
not a skip allowance. Current hosted portable preparation collects all nodes,
requires their functional owners and both reviewed inventories, excludes only
the recorded demo selectors, and independently recomputes the exact mandatory
complement in the workers and verifier. Unlisted new tests are mandatory. The
same original test code is retained, with the mixed Windows spatial and
real-DXC Candytron tests split at the neutral/actual-source boundary.

Run the on-demand tests locally with `python -m pytest <exact-node-or-file>`,
or use PR Focused Tests for an existing `tests/...` selector. Inspect the
reviewed selectors with `python tools/ci/demo_validation.py`. Optional tests
under `samples/` retain local/project execution. The Cube original Node.js
reference tests (`node --test tools/nw20/*.test.mjs`) are explicit validation
only. Main Production Demos continues independent complete shipping validation.

### Shipping targets versus engine fixtures

For the ordinary current-source plan (PR integration, push, schedule and
direct comprehensive dispatch), native targets under `fixtures/` and
neutral release fixtures remain engine checks. Registered authored
production targets, the complete Cube player, public editable samples and
the copied actual Bunt fixture do not enter the ordinary integration build.
Source enrollment, Git closure and continuity still fail closed before
selection. Main Production Demos independently enumerates the unfiltered
shipping catalog and verifies every complete FHD/QHD/UHD artifact. No
physical claim is inferred. Explicit legacy delivery profiles and the
existing exact authenticated historical NW-23 comparison retain their
original named contract. Reproduction investigations remain opt-in.

Portable engine shards and the Windows Python harness use role-parameterized reusable workflows. Windows split owners share exact YAML command bodies where identical; role guards and evidence-producing step names remain separate. Do not copy command bodies into another owner.
