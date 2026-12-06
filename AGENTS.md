# Nodewerk engineering instructions

Before designing or changing a workflow, test routing, artifact handoff, or CI
smoke, read the [CI design contract](docs/ci/design-contract.md) and complete the
[CI preflight checklist](docs/ci/preflight.md). Preserve independent exact-source
receipts, existing relevant coverage, and the boundaries between hosted and
physical proof. Do not retry an unchanged failing full run to diagnose a known
failure. Do not merge a PR without the owner's explicit authorization.

See [product CI routing](docs/ci-routing.md) for executable ownership and the
[product CI ADR](docs/architecture/0011-product-ci.md) for existing job context.


The [NW-40 engineering process](docs/engineering-process.md) is a design draft,
not an active instruction. Keep applying the instructions above.

**Proposed final entry point, for review only:** “All Nodewerk coordinators,
authors and reviewers must follow the applicable requirements of the
[engineering process](docs/engineering-process.md) and its authoritative
technical contracts. This instruction takes effect when the project owner
explicitly accepts the final revision and it is merged; no further activation
is required.” See [adoption and precedence](docs/engineering-process.md#adoption-and-applicability).
