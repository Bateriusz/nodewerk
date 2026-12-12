# CI change preflight

Read the [design contract and lessons](design-contract.md) before proposing a
job graph. Record the following in the PR before hosted qualification:

- [ ] Responsibility matrix, exact event/plan/paths and selected jobs, true
  dependencies, deadlines/workloads and clear fail/skip semantics.
- [ ] Check the [separated cadence](workflow-separation.md): normal PR updates
  create only `pr-build`; explicit `ready_for_review` creates required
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
  the prior Windows serial commands, selector surface and proof owners do
  not change. Exercise restricted,
  unsupported and nested-process cases, deterministic complete partitioning,
  exact execution counts, parent/subtest boundaries, worker loss, reviewed
  skips and mandatory checker execution. Reject missing or mismatched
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
- [ ] Production plans enumerate registered shipping demos and all FHD/QHD/UHD
  profiles, exclude fixture-only samples, independently regenerate derived
  sources and extent projections, and verify exact package/PE semantics and
  required separate-build provenance. Reject missing/tampered profiles and
  stale main before publication. Verify same-attempt immutable transfer IDs,
  independent peer delivery and overall failure. Observe actual postmerge
  current-main delivery; premerge simulation is a different evidence class.
- [ ] Record measured versus expected counts, critical path, runner-minutes,
  cache outcome, CPU and peak memory where available; no arbitrary FPS/CI cap.
  Measure time to PR build feedback, explicit integration and production
  availability separately. Preserve working portable-tool cache identity and
  cap outer workers times inner Ninja; do not infer savings from fewer steps.
- [ ] One exact hosted qualification rather than identical retry loops. A
  failure retains bounded evidence; a failed selected gate cannot seal.
- [ ] Two independent same-head approvals, green required CI and verified
  artifact hashes before any one-command whole-RTX handoff. Do not merge or
  promote without the owner's explicit decision.

See [AGENTS.md](../../AGENTS.md) and [Product CI](../architecture/0011-product-ci.md).

## NW-55 candidate-specific preflight

For the proposed [parallel raster and Windows harness route](../ci-routing.md#nw-55-parallel-native-and-windows-harness-candidate),
record the following additional evidence in PR #221. This is a checklist,
not an assertion that the candidate has passed it.

- [ ] Verify actual plan selectors, both independent consumer dependencies,
  retained raster/residual proof responsibilities, and legacy authenticated
  delivery routing (including explicit profile invariance).
- [ ] Verify immutable reader/CLI/receipt custody, same source/tree/plan and
  run/attempt, actual toolchain and local adapter, both selected consumer
  results and exact proof rollup. Reject a missing, stale, malformed or
  failed peer, including a positive witness with failed containment.
- [ ] Exercise ordered and cumulative phase boundaries, exclusive cutoff,
  original per-frame fences and cleanup, real Windows gated short process
  tree, deliberate leak and timeout; keep the first failure and do not
  treat accounting-only or unavailable member observations as a pass.
- [ ] Audit 23 + 12 + residual 10 original Windows harness nodes; no duplicates,
  missing nodes, unauthorized skip, hidden failure, or stale JUnit/audit.
  Retain Linux capacity and historical serial Windows behavior.
- [ ] Record real same-scope lane timings, queue/setup/transfer costs, runner
  allocations and aggregate runner-minutes. Separate measured outcomes from
  initial qualification envelopes. Preserve #1494 and #1495 exact identities;
  neither manual regression substitutes for the final PR integration.
- [ ] Resolve #214 dependency, current main and #221 base; verify authorized
  main-based focused/diagnostic route and actual exact-head preflight before
  another broad qualification. Obtain independent final reviews and explicit
  owner integration/adoption as applicable.

For the #1495 repair additionally verify the owning bootstrap handle closure
before job accounting (normal exit and cleanup), explicit close failure,
and the deliberate live-descendant negative. Verify channels15's proposed
540/180/360 cumulative allocations, 360 s command cap, v3 receipt and
independent verifier against the unchanged 1080 s work ceiling.
Do not mark these complete on offline simulation alone.

Review repairs P2-08/P2-09: before qualification verify that a failed
required job does not suppress the selected native rollup after authenticated
plan/checkout verification, while cancellation or a failed plan check does.
Retain valid peers and authenticated stopped evidence without changing the
required final failure. Exercise typed phase/global/local cap selection,
parent ties, directly observed prelaunch expiry versus unknown subprocess
expiry, final work cutoff and independently rejected missing or inconsistent
timing receipts. The timing receipt is required even if diagnostic trace is
unavailable. Publication is separately bounded; do not extend any budget.

P2-08b follow-up: exercise malformed first-peer JSON (top level, toolchain
files and individual digest records), malformed reader objects, and actual
invalid ZIP/CRC/compression bytes with a valid second peer and an unrelated
required-job failure. Check that the summary retains the independently
verified second proof, identifies the invalid first proof, and remains red.
Decode into a temporary directory; publish only verified payloads. Normalize
known decoder failures at the transfer boundary, not arbitrary internal
exceptions or a failed plan. Do not mark the hosted controls complete on
offline artifact fixtures alone.
