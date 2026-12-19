# Nodewerk engineering instructions

Before designing, implementing or reviewing CI-facing validation (including
new tests in otherwise Standard tasks), read the [CI design contract](docs/ci/design-contract.md),
the [responsibility matrix](docs/ci-routing.md), and the applicable
[CI preflight](docs/ci/preflight.md). Inspect the current shared mechanisms and
[focused-test reference](docs/ci/design-contract.md#focused-test-reference-and-qualification-status),
including the [candidate runnable example](tests/focused_windows_bounded_build_smoke.py)
and its [earlier Windows observation (#18, attempt 1)](https://github.com/Bateriusz/nodewerk/actions/runs/49101810141).
That observation used serial execution; the full optimized reference remains
subject to hosted qualification. The engineering process governs authority,
review and adoption.

## Demo validation ownership

Ordinary CI qualifies reusable engine contracts, not individual productions.
Do not add mandatory demo-specific tests, original-source reference
comparisons, full-film or production-resolution captures or authored-demo
verification jobs. Reproduction and requalification use existing explicit
test and qualification routes; physical RTX acceptance stays separate.
Main Production builds the complete shipping catalog and independently
verifies each unmodified FHD/QHD/UHD artifact. The reviewed premerge Production
Demos route requires separate coordinator release for an exact open PR and
explicit subset; its artifacts do not imply integration or shipping approval.
Follow [NW-57 delivery and rollout](docs/ci/nw57-delivery.md). Main Studio
delivery is a separate read-only build/verify job chain within Production Demos.
Only the independently verified Actions artifact is the final download.
There is no distribution repository, release or mutable index. No hosted export
or WARP result is physical acceptance.

## CI cadence

**Design independent CI work to run in parallel at the earliest safe point.**
Justify material serialization by a real dependency, resource bound or
isolation/evidence contract. Apply this inside every job, script, subprocess,
build/target graph and individual pytest proof, not only between jobs.
The same rule applies to current-source manual diagnostic, qualification,
RTX and production routes; a delivery profile or manual trigger is not a
reason to select legacy scheduling. Preserve genuine historical-source
compatibility and immutable redelivery contracts, not avoidable current
serial execution.
Reduce total work and the critical path before adding concurrency. Inspect
actual timings, coverage and duplicate setup/build/link/test/transfer work.
Reuse common owners, minimal tool setup and authenticated immutable outputs;
preserve independent proof arms and shared-state/WARP isolation. Bound nested
workers and build/link threads by effective CPU/RAM. A conservative serial
fallback is not a permanent design objective.

Record the dependency/resource/reuse analysis and retained serial dependencies
in the existing task design or acceptance note. Reviewers must check it,
including avoidable serialization and duplication, before approval.
Use scoped job/phase/command/cleanup deadlines, live start/end/failure logs
and existing non-gating timing reports. Compare actual hosted results;
do not set fixed CI runtime targets or minimum speedups. Never enlarge
shipping timeouts or hide failed checks. No bespoke workflows, copied
schedulers, arbitrary command inputs or permanent per-task experiments.
Shared CI/governance changes are High risk and require coordinated
single-writer ownership and the ordinary High-risk engineering process.

Use the [separated workflow responsibilities](docs/ci/workflow-separation.md).
Ordinary PR updates run **PR Build**; focused tests and diagnostic,
qualification and RTX artifacts are explicit exact-source dispatches.
Never dispatch on main and substitute a PR checkout. Required PR integration
is requested by **Ready for review**; only its exact synthetic-merge
**ci-verdict** qualifies the PR. Labels do not trigger integration.
A relevant head/base change requires fresh qualification. Manual/scheduled
regressions and timing reports cannot substitute for required green CI.
Maintain complete collected test ownership, the exact mandatory engine
complement, independently verified attempt-bound receipts and applicable
physical obligations. See [current routing](docs/ci-routing.md).

### Focused PR validation

Start from the clean shared dispatcher on current main; keep the individual
PR selection as dispatch data. Follow the
[disposable focused-test lifecycle](docs/ci/design-contract.md#disposable-focused-test-lifecycle-nw-56):
remove temporary proof/configuration paths before final qualification, keep
durable regression tests, preserve exact attempt evidence, and obtain fresh
applicable final-head checks. Select tests with the existing PR number,
source SHA, runner and JSON test list; no separate workflow or repository
approval setting is needed. Reviewers check the proposed diff for temporary
files and unintended shared CI changes, and the coordinator confirms cleanup
and the existing ci-verdict before merge. Legitimate shared infrastructure
changes follow the ordinary High-risk process.

Do not merge without explicit owner authorization.

## Engineering process

Write all public comments in English. Do not publish team members' personal
data in public comments or version-controlled repository files. Attribute
decisions and evidence by role where appropriate; follow the
[public evidence guidance](docs/engineering-process.md#evidence-means-what-it-says).

All Nodewerk coordinators, authors and reviewers must follow the applicable
requirements of the [engineering process](docs/engineering-process.md) and
its authoritative technical contracts. Use the
[engineering playbook](docs/engineering-playbook.md) for templates and examples.

These requirements take effect when the project owner explicitly accepts the
final adoption revision and it is merged to `main`. No separate process
activation is required. Until both adoption conditions are met, the existing
instructions apply.
See [adoption and applicability](docs/engineering-process.md#adoption-and-applicability).
