# Separate development feedback, integration and delivery

Status: independently approved design, implementation under qualification;
final exact-head reviews, hosted integration and owner adoption remain required.
Baseline: `7577edffcc455b11826f9ccaf5b4a344cf113f13`.

The owner requested this redesign on 2026-12-10, authorized the coordinator to
change CI and related criteria, and requested production downloads containing
FHD, QHD and UHD variants after integration to main. This authorizes design and
implementation. Final independent reviews, applicable qualification and the
owner's final integration/adoption decision still apply.

Independent Astra and Sol design reviews approved the proposal whose SHA-256
was `8b7ffb324bd0cea197a13305234e19c9ba8dd6a5c4dd45a04fd02fa874feef39`;
the coordinator recorded PROCEED before implementation. This hash identifies
that reviewed proposal, not later evidence and operating instructions added
to this document. The separately approved
[native UHD amendment](native-uhd-distribution.md) covers the bounded runtime
change needed for genuine 3840x2160 native shipping. Design approval is not
final implementation approval or a successful CI result.

## Observed problem and alternatives

The feedback loop performs much more work than a buildability check:

| Observed attempt 1 | User-visible wall time | Dominant work |
| --- | --- | --- |
| [Narrow sample PR, 48513151510](https://github.com/Bateriusz/nodewerk/actions/runs/48513151510) | 20m06s | Windows export 82s; full portable pytest 1053s |
| [Main, 48508511039](https://github.com/Bateriusz/nodewerk/actions/runs/48508511039) | 34m03s | Native exports 900s, 1440p readback 528s, portable pytest 1052s |
| [Shared PR, 48501780252](https://github.com/Bateriusz/nodewerk/actions/runs/48501780252) | 40m33s | Native exports 1066s, 1440p readback 626s |

These are different scopes, not a matched speedup experiment. The main and
toolchain-cutover logs show verified CMake/Ninja/DXC cache hits and exact
preinstalled MSVC/LLVM. Their complete Windows setup takes 60-67 seconds.
Preserve the existing Windows composite action, cache key and hash verification.

The NW-18 matched one/two-worker experiment reduced wall time from 30m19s to
19m56s, but its film arm became slower. Adding workers globally is therefore
not the solution to automatic exports, long portable tests and renderer work.
See [ADR 0011](../architecture/0011-product-ci.md) for the original cohort.

The first hosted implementation observation is [PR Build run 48545741032,
attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/48545741032):
**2m45s** creation-to-completion and **2m42s** on one Windows runner. The exact
synthetic merge `266ab3a114ce9f266a39e9ae272d81eb58097f19` compiled all three
components; build/entry checks took 73s and the unchanged cached Windows setup
67s. CMake/Ninja/DXC reported cache hits and MSVC/LLVM exact preinstalled tools.
This is the editing-loop result, not a claim that full integration acquired
the same coverage in 2m45s. Machine-readable evidence is in
[iteration-and-delivery.v1.json](../../benchmarks/ci/iteration-and-delivery.v1.json).

A second hosted observation on the complete native-UHD implementation,
[48553518127, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/48553518127),
passed in **2m52s**, with 3s queue, 66s cached setup and 77s build/entry work.
It tested merge `41c46cdfb27f6390ec69418baa0452ed3161ed51` at the same worker
policy. Both observations show the intended short editing loop; neither
substitutes for the explicit integration suite or postmerge production.

Alternatives considered:

* Keep broad CI on each push and tune caches/workers: leaves the observed
  17-minute portable barrier and production readbacks in the editing loop.
* Remove slow tests: loses independent verification and previously detected
  failures; rejected.
* Separate execution by purpose: chosen. Preserve integration evidence, run
  it explicitly when the candidate is ready, and give ordinary edits a real
  native compile result without the delivery and qualification workload.

## Workflow responsibilities

| Workflow | Trigger and identity | Work and result |
| --- | --- | --- |
| PR Build | PR open, reopen, synchronize against main; exact synthetic merge | One Windows owner, cached pinned tools, Python syntax/entry-point checks, native `nodewerkc`, `nw_procedural_image_player` and `nodewerk-studio-preview`. No full pytest, raster execution or demo publication. Result `pr-build` means buildability only. |
| PR Focused Tests | Explicit dispatch **on the PR source branch**, for an open same-repository PR and full expected head SHA equal to the workflow SHA | Requested existing pytest paths/node IDs; Linux audited workers and reviewed isolated Windows workload classes, conservative serial fallback otherwise. CPU-only/harness selections skip native provisioning. Parameters are data, never shell commands; reject invalid or stale input. No task-specific workflow file is merged. Result is scoped test evidence. |
| Integration | PR `ready_for_review` event against main; manual/scheduled runs remain regression evidence | Existing source-bound synthetic merge plan, complete collected ownership and mandatory engine complement, selected native, negative, independent build/artifact checks and `ci-verdict`. Default edits do not invoke it. New head/base invalidates stale merge qualification. Existing implementation remains reusable for delivery. |
| Diagnostic Artifacts | Explicit dispatch with exact source SHA | General compiler/player/Studio diagnostic executables and exact hashes/configuration. No physical PASS or production qualification. |
| Qualification Artifacts | Explicit dispatch with exact source/profile | Existing tested build and independent verifier routes for selected offline qualification material. No implicit physical dispatch. Current candidate native exports follow the same bounded adaptive scheduling contract as RTX native exports. Historical redelivery uses the original exact verifier and immutable artifacts. |
| RTX Artifacts | Explicit dispatch with exact source/profile | Existing immutable GPU, compact or native-film hardware bundles and verified delivery receipts. Keep same-head reviews, CI and physical handoff conditions. Producing the bundle does not run hardware or satisfy physical acceptance. Current candidate native exports share one bounded adaptive arm/reference pool; historical redelivery stays unchanged. |
| Production Demos | Main update after integration, or explicit same-repository open PR branch dispatch | Main: all registered demos at FHD/QHD/UHD. Manual: selected enrolled demos and extents (FHD default), explicitly marked premerge. Shared offline build and independent source/package/PE verification. Integrated main also runs independent portable Studio build/verify and uploads the verified ZIP as an immutable Actions artifact; never on candidate refs. No full-size hosted render, CPU crops or diagnostic package. |

Physical Validation remains an independent, explicitly requested trusted-main
workflow. Existing audition workflows retain their manual scopes.

The old `ci.yml` remains the integration implementation so historical receipt
consumers keep its identity. Its only PR trigger becomes `ready_for_review`.
Remove automatic open/synchronize/main-push and label triggers; retain manual
and weekly full regression. Click Ready for review to request qualification;
after a repair, return the PR to draft and then ready to qualify its new exact
synthetic merge. An unrelated label must not create even a skipped
`ci-verdict` check. A PR opened directly as ready still needs an explicit
draft-to-ready transition. Direct manual/scheduled regression runs do not
replace a PR-associated required check.

For compatibility, legacy `deliver:<profile>` labels may be selected when the
explicit ready transition occurs. Conflicting/unknown delivery labels fail
before work; they never trigger work by themselves. This preserves the old
`ci.yml`/pull_request/synthetic-merge artifact receipt and historical redelivery
protocol. New manual qualification/RTX wrappers execute the existing reusable
producer/verifier at the selected exact source and have their own workflow
identity. They do not advertise integration approval. Their candidate-source
mode must verify workflow branch/SHA and open same-repository PR head, and
publish source/run/attempt/role receipts. Keep the historical `qualified_run`
redelivery verifier unchanged; it must not accept a generic dispatch result as
the old PR qualification record. A coordinator checks exact required PR CI,
reviews and bundle identity before any physical handoff.

The fast result must never use the `ci-verdict` name. Do not mark missing,
cancelled, stale or failed integration as green. Keep the required-check name
and exact-head independent reviews. No branch protection, ruleset or external
coordinator configuration is weakened. Final integration must verify current
head/base/tested merge/tree against the successful integration receipt.
Confirm required-check continuity in the actual GitHub rules and the owner's
external coordinator configuration before adoption; do not infer it from a
missing permission. Earlier API observations reported an unprotected main and
empty repository ruleset list; these are historical, not proof of current
settings. The [focused lifecycle](design-contract.md#disposable-focused-test-lifecycle-nw-56)
is checked in ordinary review and integration; no new required status or
administrative approval variable is introduced.

Focused tests execute arbitrary selected-PR code, including pytest collection.
They therefore run with read-only permissions, no secrets and no persisted Git
credentials, under the PR branch's own dispatch/cache context. Never dispatch
on main and then replace its checkout with PR code. Before any code or Windows
cache setup, verify the open PR, same source repository, base main, current
branch and expected full head SHA. Keep this identity in the result. A focused
branch run cannot save into main's portable-tool cache; GitHub's branch cache
scope and the existing composite save guard both enforce that boundary.

## Operating the workflows

Open the PR as a draft and keep committing normally. `PR Build` starts
automatically. Select small existing tests as dispatch data, for example:

```sh
gh workflow run pr-focused-tests.yml --ref <pr-branch> -f pr=<number> -f source=<full-head-sha> -f runner=ubuntu -f tests='["tests/test_ci_development.py"]'
```

Use `runner=windows` when the selected tests require Windows. The reviewed
CPU-only/harness classes skip unnecessary SDK provisioning; isolated native
work receives its required tools. Unknown/changed selections use the
conservative serial route, not a separate workflow. Inspect the
[focused-test reference and qualification status](design-contract.md#focused-test-reference-and-qualification-status)
before implementing proof code, and reuse common mechanisms. Every PR starts
from the clean main template; its particular selection does not become a
workflow file or run after the PR closes. Keep disposable orchestration and
evidence under the [focused lifecycle](design-contract.md#disposable-focused-test-lifecycle-nw-56);
clean temporary paths and requalify the final candidate before integration.
The four dispatch inputs are sufficient: PR number, source SHA, runner and
test list. A new/revised selected workload declaration can be qualified on
the same authenticated PR branch without additional approval settings;
unrelated registry edits do not change affected stock-class fallback.
Admitted source dotfiles must match a complete tracked editable-source kit
and its current-attempt sealed inventory. Reviewers
and the coordinator check shared CI changes and disposable path cleanup
during existing final review, not in another workflow.

When the candidate is ready for broad premerge qualification, select **Ready
for review**, or run `gh pr ready <number>`. If it is already ready and needs
new qualification after a repair or base change, first run `gh pr ready
<number> --undo`, then `gh pr ready <number>`. Each request qualifies the
then-current synthetic merge. A direct `ci.yml` dispatch is regression evidence
and does not substitute for the PR-associated required verdict.

Request extra artifacts independently, using the exact same source branch
and its full current head SHA:

```sh
gh workflow run diagnostic-artifacts.yml --ref <pr-branch> -f pr=<number> -f source=<full-head-sha>
gh workflow run qualification-artifacts.yml --ref <pr-branch> -f pr=<number> -f source=<full-head-sha> -f profile=production
gh workflow run rtx-artifacts.yml --ref <pr-branch> -f pr=<number> -f source=<full-head-sha> -f profile=film-native
```

Use `--ref main -f pr=0` only for current main. Historical redelivery instead
selects main, the original tested source and its `qualified_run`; this hashes
and re-links the existing qualified ZIPs without executing the candidate or
starting physical validation. New qualification/RTX candidate runs publish
`verified-candidate-...` only after a successful exact-source verifier and
verification of the complete current-attempt immutable artifact set.
For native export candidates, the profile selects the required evidence
(including CPU crops for RTX film-native), not a legacy execution mode.
Both native export steps use the
[current native artifact export contract](design-contract.md#current-native-artifact-export).
The historical delivery and redelivery compatibility routes are distinct.

A main push associated with a merged PR starts `Production Demos`; direct
main pushes without a merged PR do not request shipping. Manual dispatch on
the actual open PR branch, including Draft, requires its current full head
SHA, PR number, and JSON arrays of enrolled demo IDs and selected extents.
See [NW-57 delivery and rollout](nw57-delivery.md) for admission, authority,
examples and the unqualified rollout prerequisites. Its `demo-...-FHD-QHD-UHD-<source>-attempt-<attempt>` downloads appear separately
for successfully verified demos. The intermediate `production-input-...`
archives are not the published production result.

The Production matrix admits the complete current shipping catalog within the
GitHub concurrency budget; its bound follows the catalog rather than a fixed
four-demo wave. One Windows preparation owner serves the exact admitted
plan once per run. Main and candidates selecting any native target prepare
the common Release template and canonical graph-digest helper. A film-only
or sample-only candidate prepares only the helper and its authenticated
active-tool identities, not a Release build or CMake cache. A mixed plan's
film shards use the verified helper, not the Release template.

The version 2 receipt binds mode, exact file inventory, plan, source, tree,
run and attempt, and is authenticated before consumer setup. Every consumer
compares local MSVC compiler/linker, explicit DXC, Ninja, CMake and tracked
toolchain-file bytes with those sealed by the preparation. Paths in a full
producer's CMake cache never select consumer tools. The film path also
checks actual tool bytes for each linked profile and admits the helper
against golden vectors in its private scratch. Independent native arms never
share object trees, mutable caches or generated players. The separate Linux
verifier and publication freshness gates are unchanged.

The 20-minute preparation limit includes setup. The direct production.yml
workflow checks its exact provider ref, immutable source/checkout and event
before a read-only, exact-attempt lookup of its own job (main prepare or
candidate-prepare). The lookup binds the provider start to a conservative
same-runner monotonic cutoff. The owner reserves two minutes for transfer and 20 seconds
within its own limit for retirement. Validation, compile, sealing and private
scratch cleanup must retire before the pending directory becomes eligible
for upload. A failed preparation blocks the whole batch; a fast failure is
not an improvement in shipping time.

Current Windows integration separates the GPU/capability producer
(`native-artifacts`), generated runtime inputs (`generated-artifacts`) and
the residual `windows-native-proofs` owner. For current GPU + canonical
plans the latter already runs on a pinned Windows host, so it alone builds
the independent NW-07 diagnostic sibling before signing its final receipt.
Other and historical plans retain the original Windows production owner.
The Linux readiness jobs depend on the appropriate native producer. Only
the canonical input may require polling after the GPU producer has finished:
it is a mid-job upload on the existing production host. Wait for its exact
successful marker and available archive, not for that host to finish other
work. No known failed/cancelled producer grants a new admission. Early
admission does not waive later failure: both native producers and the residual
and production jobs still have to satisfy the independent final verdict.

Explicit delivery of supported historical sources keeps its original planner
and verdict protocol. When that planner does not declare the two new producer
roles, `legacy-native-producer` executes the former combined early-upload
steps under the workflow owner, and `ci-verdict` consumes that legacy result
without presenting it as a new current-plan owner. The current plan never
uses that compatibility path. Historical GPU admission still requires a
successful terminal `windows-production` from the exact provider attempt
before invoking the old checkout's stock oracle. This guard and the oracle
share one 45-minute work window. Current consumers do not inherit that barrier.
The moved NW-07 diagnostic still runs after an unrelated residual proof
failure when its exact checkout and tool setup succeeded; its build requires
its own configure success, and cancellations never start the work.

A complete production rerun uses a new attempt identity, including in its final
download names. Earlier independently verified peer artifacts remain immutable;
do not overwrite them or combine them with a different attempt's receipt.

GitHub exposes newly added manual workflow entry points after the workflow is
present on the default branch. Before initial adoption, retain the automatic
PR Build and explicit existing integration route as hosted evidence; do not
claim an unobserved manual or postmerge event has been exercised.

## Test and evidence transfer

The current unified adaptive policy changes both cadence and ownership of
claims. Preserve reusable engine and shipping integrity obligations; the
owner-authorized demo validation lifecycle supersedes historical demo gates.

| Current obligation | New owner |
| --- | --- |
| Real Windows compiler/player/authoring compilation | Every PR Build, also integration |
| Complete collected portable inventory, mandatory engine complement and allowed skips | Explicit integration and scheduled regression; reviewed authored demo checks are on demand |
| Core reproducibility, native lifecycle, Studio/geometry/compact/GPU contracts | Existing integration jobs and independent receipts |
| Neutral whole-film engine and fixture archive verification | Integration; postmerge production independently verifies the complete authored shipping catalog |
| Actual native UHD lowering, pinned DXC, ordinary Windows linking and C++ package admission | Existing `windows-film` integration owner builds one neutral UHD package/PE and retains selected reusable native predicates; `ci-verdict` independently reopens its immutable current-attempt inputs on Linux |
| Authored demo reference, visual, native image and production-scale readback | Explicit reproduction/requalification only; physical RTX where required. No substitute hosted demo rendering gate |
| Optional diagnostic probes and qualification packages | Explicit corresponding artifact workflow |
| Device/driver image, RTX dispatch, display/audio and performance | Existing physical claims and exact artifact/role, never a build-only substitute |

The existing #138 work owns the concrete Hotel Corridor proof transfer;
#144/#145 is a separate canonical-chart consumer, and #154/#168 owns shared
physical evidence custody. Their first observations, unresolved
physical gates and separate adoption decisions remain traceable. This workflow
split is not a retrospective PASS or an automatic resolution of those tasks.
Current cache behavior from #166/#169 remains unchanged. The #150 oracle lesson
also applies: never pair a current consumer with a different run attempt merely
because a producer succeeded earlier.

The owner's current redesign instruction prospectively replaces the old
cadence/topology restrictions in closed NW-10A (#37), NW-14A (#55) and NW-18
(#57): a fixed number of native lanes, comprehensive work on every main push,
and the former instruction not to redesign the workflow are not constraints
on this new implementation. Their correctness, source custody, independent
rebuild and capability boundaries remain. NW-48/#151 and NW-49/#159 remain
authoritative for hosted-versus-physical claims and avoiding unchanged failed
retries. No old acceptance result or closed-task history is rewritten.

## Production and source authority

Use the existing production and editable-sample registries; reject duplicates,
missing inputs and unknown runnable entries. Enrolled `fixture_only` release
samples are excluded from ordinary production downloads; neutral engine fixtures
are integration controls, authored fixtures are explicit qualification only.
The baseline therefore has seven registered native productions/studies and
Cube; newly merged non-fixture samples enter the production catalog through
their existing enrollment. A matrix shard owns one demo and
all three resolutions. The production plan names source SHA/tree, each input
Git blob, profile extents, toolchain and expected variant roles. All outputs
are independently checked against that exact plan and source, not trusted
because a builder or checksum manifest says they are valid.

For whole-film graphs, use ordinary `nodewerkc export --render-profile` and
the existing package/PE verifiers. Preserve canonical source graphs and scores.
For native productions with `derived-from-tracked-json` authority, independently
regenerate and stage the source graph first using `_derived_graph_source` and
its original tracked JSON closure; its logical graph path is not a tracked
file. Bind that regenerated content explicitly. Then use the existing
`write_native_variant` transformation,
which projects only render extent/work profile and output dimensions. Bind
the original graph and this explicit transformation to a new shipping role;
do not alter the historical FHD qualification predicate to accept arbitrary
extents. Regenerate the expected projected graph independently and verify
authored content, score, package resources, render extent and executable
closure. The new profile-aware shipping role independently reopens and
re-lowers every output profile. Existing FHD-only `release_sample_delivery` historical qualification retains
its explicit route; neutral engine controls remain in integration. Authored
sample fidelity is not a mandatory hosted gate and production shipping does
not implicitly run it.
Keep required independent A/B builds where the source contract
requires them. A copied build cannot stand in for the second build.

### Reconciliation with Candytron/Bunt on main

While this redesign was being qualified, PR #171 merged as
`f62341039c856b4b9dc079176ca41bdcd002de82`. Its public
`samples/candytron-opening` enrollment joins the production catalog; the
`candytron-bunt-mixed` fixture remains integration-only. Astra and Sol reviewed
the following amendment independently, and the coordinator recorded PROCEED
in PR #172 before its implementation. It preserves the owner's requirement
that each enrolled demo ship all three resolutions.

Use the existing raster lowerer's explicit extent projection for FHD, QHD
and UHD. Preserve the authored scene, geometry, material, camera, clock,
aspect and score; project only the canvas and its centered authored-aspect
viewport. Both readers require each reached raster bank to match the CFA1
atlas/master extent and keep exact attachment ownership, output bytes,
dispatch, viewport bounds and immutable bank re-entry. Raster attachments
remain under the ordinary resource cap; this route does not borrow the
separate non-cue native-UHD exception. All-raster films omit unused prepared
storage; mixed films admit it only through the existing reachable SDF proof.
The existing extended-cue and coda restrictions remain.

Historical amendment (superseded for ordinary integration by the unified
demo-validation policy): the independent shipping verifier compares all lowered root signatures and
each shader's actual initialization-selected root and stage. Re-sealing a
modified viewport, scene or package cannot replace independent source
verification. Portable tests exercise public and mixed sources at all three
extents, including a compiled C++ reader and re-encoded negative cases. The former separately selected authored Bunt test in `windows-authoring`
is not ordinary integration under the current policy. Keep its explicit
requalification route and independently verify all shipping profiles in
Production; no FHD/RTX evidence is promoted to QHD/UHD physical qualification.

Publish one downloadable package per demo only after all three extents pass
and a current-main freshness check still matches the planned revision. Reject
a superseded source before Windows setup, input transfer, independent
verification and publication. Scope workflow concurrency by source and shard
concurrency by source/demo. After current-main merged-PR admission, retire
only older active production push run numbers for this workflow/main branch;
recheck freshness before cancellation. An old rerun (retaining its original
run number) or delayed matrix shard must never cancel a newer revision's work.
Include relative launch instructions, hashes, source identity and build-only
claim boundaries. A failure in one demo does not suppress independently
verified peers, but the overall production run remains failed. This does not
claim visual fidelity, audible synchronization or hardware performance.

## Capacity, cache and cancellation

* Apply the [controlling parallelism and reuse rule](design-contract.md#ci-design-and-change-admission)
  at workflow, job, target, subprocess and proof-phase level. PR Build uses
  one Windows runner, one Release root shared by compiler/player and a private
  Debug Studio root. Start Studio after generated-header prerequisites,
  not an unrelated completed player link. Overlap independent Python work;
  use measured CPU/RAM and link budgets rather than a fixed Ninja count.
* Production shards independent demos; each owner builds all three profiles,
  sharing configuration where appropriate. Integration uses independent
  engine owners, CPU-sized Linux portable workers and the two isolated
  Windows harness shards. Focused Windows workloads use audited workers
  only under reviewed admission; CPU-only/harness classes skip native
  setup. Unclassified/shared-native work and contentious WARP stay serial
  where required, but independent internal preparation remains eligible
  for bounded parallelism. Auto native/film build budgets replace
  historical fixed 2x2 and 1x2 settings; numeric pairs are explicit benchmarks
  or authenticated older-source compatibility only. Bound nested worker,
  Ninja and linker slots by actual allocation and available RAM.
* Preserve earliest authenticated readiness, overlap independent work before
  artifact waits, and avoid global producer-completion barriers. Share
  verified immutable inputs and common workflow definitions, never foreign
  CMake/object trees or independent proof-arm state. No redundant owners,
  per-task workflows or permanent experimental matrix.
* Separate job, phase, command and transfer deadlines; live console start,
  completion, elapsed and failure markers identify the causal operation.
  Measure setup, queue, critical path, runner-minutes and resource usage;
  the non-gating timing report cannot replace evidence.
* Cache only verified portable tool payloads under the existing identity.
  Exact preinstalled MSVC/LLVM reuse remains. Do not cache opaque installed
  toolchains, foreign object trees or previous-head proof results.
* Cancel superseded PR Build runs within that PR. Production uses source-scoped
  concurrency and per-source/demo shard groups; only after current-main
  admission may its isolated main retirement owner cancel older production push run numbers.
  Recheck freshness and never cancel a newer source. Stale shards cannot
  publish; avoid a global main cancellation group. Explicit integration,
  diagnostics, focused and hardware campaigns retain separate exact identities.

## Verification and rollout

Before hosted work: actionlint/YAML; positive and negative trigger selection
(including unrelated labels before and after failed integration);
actual fast-build command construction and exit propagation; focused selector
and stale PR rejection; complete registry/profile coverage; tampered/missing
variant and input rejection; exact attempt/source binding; required existing
CI routing and portable ownership tests. Test real shell behavior in Windows.

Publish the first coherent increment as a Draft PR. Observe one automatic
PR Build, repair actual failures with targeted evidence, and request explicit
integration once the implementation and relevant local tests are ready.
Benchmark time to build feedback separately from integration time and
production availability. Report actual scopes, queue/setup/work time, cache,
runner minutes, resource allocation and worker policy, observed overlap and
remaining bottlenecks. No fixed CI performance target or minimum speedup;
scoped failure-containment deadlines still apply. Do not invent a speedup
for unobserved work.

Preserve the first failing command in a small diagnostic artifact when the
complete job log is too large or unavailable. The NW-10 command wrapper streams
the original output, retains at most 64 KiB per command, preserves the actual
child exit code and records selected source separately from the control SHA.
Diagnostic records are explicitly nonqualifying; upload them after failure
without letting them satisfy the failed ledger or completion receipt. Older
supported source rebuilds lacking the wrapper still execute their original
commands. The independently approved
[matched decoder-cost control](native-uhd-distribution.md#matched-decoder-cost-control-amendment)
keeps the UHD implementation from contaminating the compact decoder comparison.

Exercise the production builder/verifier with the new profile role before
adoption, and inspect its first postmerge current-main run and all expected
three-resolution downloads. Do not claim that a premerge simulation proves
the postmerge event or actual delivered artifacts.

Final review checks executable triggers, evidence transfers, actual
parallelism/reuse, resource bounds, clean-template lifecycle and all CI
instructions together. Require the hosted reference and lifecycle evidence
defined in the [CI design contract](design-contract.md#focused-test-reference-and-qualification-status);
do not report the earlier serial smoke as qualification of the optimized
candidate. Update AGENTS, process/playbook, contract, preflight, routing and
ADR entry points coherently. Adoption occurs with the owner's final acceptance
and integration; until then, main's existing CI is authoritative.
