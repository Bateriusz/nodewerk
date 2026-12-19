# CI change preflight

Before designing any CI-facing validation (also in Standard tasks), read the
[design contract](design-contract.md) and
[focused-test reference and qualification status](design-contract.md#focused-test-reference-and-qualification-status).
Inspect the current shared dispatcher, the
[runnable candidate example](../../tests/focused_windows_bounded_build_smoke.py)
and [earlier Windows observation (#18, attempt 1)](https://github.com/Bateriusz/nodewerk/actions/runs/49101810141);
that serial run does not qualify the new multiworker route. Apply this checklist
proportionately in the existing design/acceptance and review records; a normal
regression using an existing route does not need a new governance sign-off.
Record applicable evidence before hosted qualification:

- [ ] Audit the actual workflow graph, prior failures and job/step timing; map
  every selected job, command, test and artifact to its distinct reusable
  claim, owner, event/plan/paths and consumers. Identify duplicate setup,
  builds/links, execution and transfers across all affected routes. Reuse
  existing shared definitions and verified outputs; justify any additional
  job/runner with true dependencies, cost and retained independent evidence.
  Check the actual target closure of each CMake build against the subsequent
  predicates, including all independent A/B and Debug arms. For same-tree
  work combine compatible Ninja targets; for disjoint roots check their
  shared CPU/RAM pool, nested child budgets and exact success results.
  Verify whole-film/single-target linker budgets and multi-target link caps
  without changing shipping LTO, hardening or independent proof semantics.
  Identify independent subprocesses, shader/package compilation, parameterized
  cases and proof phases even inside a single pytest node; overlap independent
  work at the earliest safe point and explain retained material serialization
  by actual dependencies, resource limits or isolation/evidence needs.
  Verify minimal pinned tool requirements, disjoint mutable roots and
  authenticated immutable same-attempt reuse. No per-task/demo workflow,
  selector-specific forks, arbitrary command inputs, copied scheduler or
  permanent benchmark matrix. Use existing explicit dispatches and timing report.
  Independent reviewers check avoidable serialization and duplication as
  well as correctness; material unresolved findings block approval.
- [ ] Record distinct justified job, phase, command and transfer budgets;
  start phase clocks at the actual operation, bound cleanup and child
  retirement, and preserve the first failing command and exit code. Verify
  live console start/end/elapsed/failure markers and useful long-command
  progress, not just a final artifact or global timeout. No shipping timeout
  extension, hidden failure, or unqualified partial receipt.
- [ ] Check the [separated cadence](workflow-separation.md): normal PR updates
  create fast build feedback only, not full integration; explicit
  `ready_for_review` creates required
  integration; unrelated labels create no `ci.yml` check, including after a
  failed integration. Reject conflicting/unknown legacy delivery profiles.
  A fast or manual/scheduled result must not replace PR-associated
  `ci-verdict`; test stale head/base and missing/cancelled/failed results.
- [ ] For focused tests and candidate deliveries, authenticate the open
  same-repository PR, base main, current branch and full source SHA before
  code/cache setup. Verify branch dispatch context, read-only permissions,
  no persisted credentials, safe nonempty test selection and stale-input
  rejection. Do not dispatch on main and then execute PR code. Preserve the
  historical `qualified_run` receipt predicate under its original identity.
  Trace manual and automatic current-source caller inputs through reusable
  workflows to actual resource, linker and process-owner settings. A profile
  may select different evidence, not silently revert to legacy scheduling.
- [ ] Apply the [hosted and physical verification policy](design-contract.md#hosted-and-physical-verification-policy).
  For offline export, verify pinned tools, exact source/tree/plan, selected
  artifacts and negative controls; check separate build provenance and output
  equality where required. Neither offline export nor portable schema/receipt
  validation needs an adapter identity. For hosted functional execution, name
  the supported operation, independently demonstrated eligibility, actual
  path, applicable lifecycle, checked result and negative control. Identify
  the selected backend/adapter when the operation uses one. Distinguish an
  expected typed unsupported result from unexpectedly missing required execution.
  For a transfer, map original obligations to retained hosted witnesses and
  physical operation/unchanged predicates, first observations, exact artifact,
  actual device/driver, evidence owner, independent verifier and outstanding
  gate. Link the reviewed equivalent replacement and scoped adoption before
  changing routing. For an owner-approved historical STOP/NARROW, link the
  original result, uncertainty, surviving gates, successor and reopening
  criterion; do not reclassify failure or missing physical evidence as PASS.
- [ ] Apply the demo validation lifecycle: inventory all automatic test and
  artifact producer/verifier entry points, remove product-specific rendering,
  source-reference and visual acceptance from hosted integration, keep
  reusable engine contracts and independently verified production artifacts.
  Document on-demand reproduction and exact physical evidence ownership.
  Check that a new demo cannot add a mandatory hosted fidelity gate. Verify the
  complete collected ownership, exact explicit on-demand selector inventory and
  disjoint mandatory engine complement; no new tests are silently excluded.
- [ ] Generated native artifacts link once, discover actual PE imports and
  seal the unique read-only manifest binding; verify deterministic clean
  builds, runtime rejection and dependency/security invariants. Nonshipping
  fast functional templates cannot enter release inputs or production export.
  Inspect linker timings and child CPU budget; no shared independent-arm cache.
- [ ] For each mandatory capture, identify the reusable predicate, minimum
  raster, ticks, independent oracle/negative control and measured cost; verify
  actual captured dimensions. Keep full-raster, demo parity and physical
  qualification separate and use distinct evidence roles. Check ordinary,
  explicit and historical source-bound routing before adoption.
- [ ] For an exceptional mandatory production-scale **synthetic engine** workload, link
  the smaller-witness insufficiency, demonstrated bound/deadline and stop
  condition, independent design reviews and scoped coordinator decision.
  On recurrence, link the prior evidence and record what the coordinator and
  reviewers found applicable to analogous consumers before changing a gate.
- [ ] Clean checkout, actionlint/YAML, synthetic pull-request merge event,
  negative/fork/unknown and mixed paths, historical delivery and exact owners.
- [ ] Collect the real portable suites against the required node inventory.
  Verify pinned tools, no-exception and /WX flags, imports/ABI, and CRLF/LF.
- [ ] For portable pytest changes, apply the
  [capacity and qualification rules](design-contract.md#portable-pytest-capacity-and-qualification).
  Observe the actual Linux hosted allocation and launch count and verify that
  Windows allocation, worker count and exact reviewed independent harness
  selection; admit reviewed isolated Windows workloads and retain serial shared/native owners and the selector surface.
  Verify the detected build budget in every current runner, including nested
  pytest children and explicit benchmark pairs. Exercise restricted,
  unsupported and nested-process cases, deterministic complete partitioning,
  exact execution counts, parent/subtest boundaries, worker loss, reviewed
  skips and mandatory checker execution. Check every reviewed retained
  wire-family node is collected once, assigned to the same shard, runs in a
  private package directory and uses a single fresh immutable reader; fail
  on a failed/interrupted build or changed reader bytes. Exact authored Debris
  checks stay collected and explicit, with neutral mutations retained.
  Reject missing or mismatched
  same-attempt producers before artifacts and test both current and
  authenticated historical delivery routes. Measure the portable critical
  path and the planner-to-verdict wait separately.
- [ ] Reproduce the actual native fixture and negative control; report what
  could not be run locally. For an affected new native launch or platform
  boundary, test the smallest relevant real operation before costly dependent
  work. Real Windows PowerShell 5.1 before hardware handoff.
- [ ] One shared build where possible; authenticate exact artifact IDs,
  source/tree/plan/role digests and receipts. Check producer failure/missing/
  cancelled/skipped and stale/foreign payloads; verdict checks causes first.
  For affected mixed proof lanes, pair an intact peer with missing, malformed
  or wrong-attempt evidence and a failed selected proof. Preserve separately
  verified peers while keeping the overall failure. Exercise closed generic
  allowlists and explicitly scoped fixture permissions. When a deadline
  applies, include setup, extraction and cleanup; check overrun and error
  precedence without changing typed optional no-go semantics.
- [ ] Automatic main production plans enumerate registered shipping demos and
  all FHD/QHD/UHD profiles. Manual candidate plans select a nonempty exact
  subset of that checkout's eligible catalog and extents; independently
  regenerate selection from the dispatch. Both exclude fixture-only samples, independently regenerate derived
  sources and extent projections, and verify exact package/PE semantics and
  required separate-build provenance. Reject missing/tampered profiles and
  stale main at admission, transfer, verification and publication. Verify
  source-scoped concurrency and cancellation of only older admitted production
  push run numbers; stale reruns and delayed shards cannot cancel newer work.
  Verify candidate mode, same-source separation, stale/fork/closed PR rejection,
  selected-profile producer/receiver inventory, and that only the main-push
  `plan` job carries job-scoped `actions: write` for retirement while candidate
  jobs remain read-only. Verify the effective workflow-token permission and
  denial of cancellation from candidate contexts; YAML checks do not replace
  that service evidence or the portable Studio readiness probes. No separate
  environment or App is part of this Actions-only route (see
  [delivery and rollout](nw57-delivery.md)).
  Verify the Studio producer/independent verifier role, exact same-attempt
  transfer bytes and independent pinned upstream acquisition; final Actions
  artifact is created only after verification and a fresh main check.
  Verify read-only Studio jobs, unique run/attempt-bound artifact names,
  downloadable ZIP/checksum/receipt and no external release/index mutation.
  Verify same-attempt immutable transfer IDs,
  independent peer delivery and overall failure. Observe actual postmerge
  current-main delivery; premerge simulation is a different evidence class.
- [ ] Record measured versus expected counts, critical path, runner-minutes,
  cache outcome, CPU and peak memory where available; report actual overlap,
  stage timings, hardware/queue/cache variation and residual bottlenecks.
  Measure time to PR build feedback, explicit integration and production
  availability separately. No fixed CI runtime goal, minimum percentage
  speedup or performance acceptance threshold; scoped failure deadlines
  still apply. Preserve working portable-tool cache identity and cap outer
  workers times inner Ninja; do not infer savings from fewer steps.
- [ ] One exact hosted qualification rather than identical retry loops. A
  failure retains bounded evidence; a failed selected gate cannot seal.
- [ ] Two independent same-head approvals, green required CI and verified
  artifact hashes before any one-command whole-RTX handoff. Do not merge or
  promote without the owner's explicit decision.

See [AGENTS.md](../../AGENTS.md) and [Product CI](../architecture/0011-product-ci.md).

## Unified CI preflight

- [ ] Verify ordinary current plans contain only engine proofs; authored demo qualification is explicit and independent. No registered native production, historic production CPU/inspection oracle, NW-17 authored film or Asteroid Tunnel showcase in mandatory current integration. Neutral UHD package admission, independently bound PE/decoder and reconstruction ABI remain.
- [ ] Check the shared NW-02 helper is authenticated against the current source, exact producer payload, local pinned tools and golden vectors before use. No foreign CMake state or independent clean-build arm reuse.
- [ ] Route NW-01 independent build qualification by build inputs; comprehensive and unknown-diff runs retain it.
- [ ] Keep the four-frame neutral spatial runtime witness in the current core raster owner; verify source/tool/reader hashes, scalar positive and stale-A negative, exact hot/cold bytes, INIT counts, bounded phase/command and first-failure evidence. Historical authored Bunt qualification remains separate.
- [ ] Verify current NW-11 integration and GPU delivery select the physical-only
  Mesh/Ray allocation, retain both exact independent artifact builds/bindings
  and all four supported Common/fallback command smokes, and require both
  explicit dispositions at verdict. Verify older source plans retain their
  original optional route; no PASS or unsupported classification for unrun
  specialized hardware operations. Check both GPU bundle owners and record
  pending applicable physical evidence separately.
- [ ] Check independent neutral NW-17 re-lowering for all three modes, foreign
  scene/schedule/shader/cue negatives, actual adapter and retired Common command
  stream. Check the six 96x54 closed-section precision captures retain the
  original selected FHD rays, pass independent numeric expectations and
  precision rejection, and require the exact bounded payload at verdict.
- [ ] Verify the compact build precedes artifact waits, exports follow
  immutable verification, NW-01 independent A/B arms have disjoint clean
  roots and partitioned CPU slots, and bounded Section Loft package workers
  have separate caches with serialized captures. For the selected shared Common
  reader, check exact source, configuration, local tool hashes, successful
  spatial observation, immutable attempt-specific transfer and independent
  loft reader binding; never import a foreign CMake build tree or retry a
  failed selected transfer. Compare actual hosted phase
  times, including slower runners, without weakening qualification.
- [ ] Audit disjoint portable shards, 23 + 12 + residual 10 Windows harness nodes, authenticated reusable-workflow job identities, and exact-source receipts.
- [ ] If an explicit historical or reproduction qualification is affected,
  verify its original same-host reader, source/archive inventory, timing,
  per-frame fences, declared cutoff and process-tree retirement as applicable.
  Do not restore the retired experimental start004 gate/workflow or its
  production-specific timing machinery to ordinary CI.
- [ ] Validate historical delivery with its authenticated source and original contract; only genuinely skipped absent owners may be omitted.
- [ ] Record queue, setup, phase durations, critical path, runner-minutes and
  observed resource allocation on comparable real hosted runs. Verify new
  split owners do not repeat proof execution or add an unnecessary global
  barrier. Offline controls are not hosted qualification or measured speedup.

### Focused lifecycle gate

- [ ] Start from the current-main neutral shared dispatcher; classify each
  validation addition as durable regression, general infrastructure or
  disposable task-only orchestration. Select exact nodes through dispatch
  data; check the committed workload registry and unchanged transitive inputs
  for unchanged classes (or the new/revised selected declaration being qualified),
  private scratch, CPU/RAM/nested budgets and
  justified dependent/shared-state stages. Serial fallback is containment;
  CPU-only/harness workloads must not acquire unused native tools.
- [ ] Remove disposable paths before the final candidate, preserve reusable
  regression tests and durable evidence links, and obtain new applicable
  final-head evidence and ci-verdict after cleanup. No stale green or
  unreviewed head-equivalence shortcut. For lifecycle adoption or a material
  change to the shared lifecycle, additionally demonstrate two distinct PR
  workloads using the same template without cross-PR state/configuration
  and a fresh branch inheriting only the clean template.
- [ ] During ordinary final review and integration, check the exact prospective
  merge tree for unintended shared CI changes and disposable helpers or
  configuration, including additions, renames and relocated files. Confirm
  deliberate shared CI changes follow the existing High-risk review and
  owner scope. Retain the existing ci-verdict and owner merge authorization.
  No separate status check, approval variable or workflow is needed.
- [ ] Where the workload/classifier is affected, verify changed-input or
  cross-class harness selectors execute the exact selected nodes serially
  with their behavior opt-in (changed inputs use fallback for stock classes).
  Verify new/revised selected declarations can qualify exact-node workloads
  without extra dispatch authorization; unrelated registry edits/reformatting
  must not admit affected unchanged classes. Confirm initial adoption versus
  unreadable base. A skip is not success. For each focused run, verify actual
  selected results, safe evidence paths and exact repository/PR/head/base/run/
  attempt, audited workers where admitted, and failure retention. Verify
  admitted source dotfiles are in a complete tracked kit with exact bytes and
  enclosing current-attempt seal, and reject unrelated, modified/resealed,
  unsealed or foreign metadata through the generic upload interface.
- [ ] For initial adoption or material changes to focused scheduling/ownership,
  qualify the canonical focused example on the real shared workflow:
  minimal setup, independent native work with adaptive linker/child budgets,
  verified immutable reuse, justified exclusive/dependent stage, live
  progress, exact aggregation and bounded failing-child retirement. Link
  actual hosted run/attempt and adopted implementation from the contract,
  AGENTS, playbook and this preflight. The candidate smoke's earlier serial
  evidence does not establish this exit. Report comparable actual timings;
  never claim unqualified work as passed or optimized.
- [ ] For changes affecting these owners, check bounded provisioning children
  and Linux verifier process groups with failed, stalled and queued-arm controls; a failed owner cannot promote
  partial output or discard unconfirmed scratch. Verify the live aggregate
  sampled replay clock and source-scoped production retirement against stale,
  active and queued runs.
- [ ] For affected current-source native artifact candidates, verify the
  [native artifact export contract](design-contract.md#current-native-artifact-export):
  exact selected Common/Fallback/DXR/DXR-copy arms, reference scope (including
  ordered ticks and native dimensions), one authenticated helper, private
  roots, measured CPU/RAM and equal Ninja/LTCG allocations for reproducible
  arms. Check first-fault retirement, build-only exclusion of reference work,
  foreign-result rejection, exact aggregation, actual overlap and live phase
  timings. Compare against equivalent prior coverage, including preparation
  and final verification, without claiming a speedup before hosted evidence.
  Historical delivery/redelivery must retain its original contract.
