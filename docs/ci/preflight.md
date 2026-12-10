# CI change preflight

Read the [design contract and lessons](design-contract.md) before proposing a
job graph. Record the following in the PR before hosted qualification:

- [ ] Responsibility matrix, exact event/plan/paths and selected jobs, true
  dependencies, deadlines/workloads and clear fail/skip semantics.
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
- [ ] For an exceptional mandatory production-scale hosted workload, link
  the smaller-witness insufficiency, demonstrated bound/deadline and stop
  condition, independent design reviews and scoped coordinator decision.
  On recurrence, link the prior evidence and record what the coordinator and
  reviewers found applicable to analogous consumers before changing a gate.
- [ ] Clean checkout, actionlint/YAML, synthetic pull-request merge event,
  negative/fork/unknown and mixed paths, historical delivery and exact owners.
- [ ] Collect the real portable suites against the required node inventory.
  Verify pinned tools, no-exception and /WX flags, imports/ABI, and CRLF/LF.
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
- [ ] Record measured versus expected counts, critical path, runner-minutes,
  cache outcome, CPU and peak memory where available; no arbitrary FPS/CI cap.
- [ ] One exact hosted qualification rather than identical retry loops. A
  failure retains bounded evidence; a failed selected gate cannot seal.
- [ ] Two independent same-head approvals, green required CI and verified
  artifact hashes before any one-command whole-RTX handoff. Do not merge or
  promote without the owner's explicit decision.

See [AGENTS.md](../../AGENTS.md) and [Product CI](../architecture/0011-product-ci.md).
