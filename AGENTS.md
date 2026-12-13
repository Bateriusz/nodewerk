# Nodewerk engineering instructions

Before changing or reviewing CI, read the [CI design contract](docs/ci/design-contract.md),
the [responsibility matrix](docs/ci-routing.md), and complete the
[CI preflight](docs/ci/preflight.md). The engineering process governs
authorization, review and adoption.

## Demo validation ownership

Ordinary CI qualifies reusable engine contracts, not individual productions.
Do not add mandatory demo-specific tests, original-source reference
comparisons, full-film or production-resolution captures or authored-demo
verification jobs. Reproduction and requalification use existing explicit
test and qualification routes; physical RTX acceptance stays separate.
Main Production builds the complete shipping catalog and independently
verifies each unmodified FHD/QHD/UHD artifact. No hosted export or WARP
result is physical acceptance.

## CI cadence

Audit the existing graph, actual command timings, coverage, historical
failures and duplicated operations before changing CI. Reuse shared
definitions and authenticated immutable outputs; preserve independent proof
arms. Schedule independent work in parallel, detect effective CPU/RAM on
each runner, bound nested workers, Ninja and linker threads, and serialize
contentious WARP/shared-state operations. Do not hard-code ordinary runner
capacity or introduce redundant workflows, jobs, builds or test execution.
Use scoped phase/job/command deadlines and live console start/end/failure
markers, not a single opaque timeout, larger shipping timeouts or unchanged
red-run loops. Use existing diagnostics and non-gating timing reports; do not
create permanent experiment workflows or per-task CI machinery.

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
final adoption revision and it is merged to `main`. No further activation is
required; until both conditions are met, the existing instructions apply.
See [adoption and applicability](docs/engineering-process.md#adoption-and-applicability).

### Focused PR validation

Use the neutral PR Focused Tests dispatcher and the disposable namespaces defined in [the CI design contract](docs/ci/design-contract.md). Never merge a task-specific pipeline or disposable proof helper. Retain reusable regression tests, clean temporary paths before final qualification, and use the exact-head/base owner-authorized infrastructure route for shared CI changes. The final integration verdict remains independent of focused evidence.
