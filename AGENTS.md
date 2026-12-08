# Nodewerk engineering instructions

Before designing or changing a workflow, test routing, artifact handoff, or CI
smoke, read the [CI design contract](docs/ci/design-contract.md) and complete the
[CI preflight checklist](docs/ci/preflight.md). Preserve independent exact-source
receipts, existing relevant coverage, and the boundaries between hosted and
physical proof. Do not retry an unchanged failing full run to diagnose a known
failure. Do not merge a PR without the owner's explicit authorization.

See [product CI routing](docs/ci-routing.md) for executable ownership and the
[product CI ADR](docs/architecture/0011-product-ci.md) for existing job context.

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
