# Nodewerk engineering instructions

Before designing or changing a workflow, test routing, artifact handoff, or CI
smoke, read the [CI design contract](docs/ci/design-contract.md) and complete the
[CI preflight checklist](docs/ci/preflight.md). Preserve independent exact-source
receipts, existing relevant coverage, and the boundaries between hosted and
physical proof. Do not retry an unchanged failing full run to diagnose a known
failure. Do not merge a PR without the owner's explicit authorization.

See [product CI routing](docs/ci-routing.md) for executable ownership and the
[product CI ADR](docs/architecture/0011-product-ci.md) for existing job context.

## Demo validation ownership

Follow the [demo validation lifecycle](docs/ci/design-contract.md#demo-validation-lifecycle--owner-policy). Mandatory hosted CI tests reusable engine contracts and independently verifies exported production artifacts; demo-specific source/scene/pixel/playback fidelity tests belong to explicit reproduction and physical validation, not ordinary integration. Do not treat a hosted build as a physical PASS.

## CI cadence

Use the [separated workflow responsibilities](docs/ci/workflow-separation.md).
Ordinary PR updates run **PR Build** (`pr-build`): real compiler, player and
Studio compilation using the existing verified toolchain cache. Request focused
tests or diagnostic, qualification and RTX artifacts through their dedicated
manual workflows when the work needs them. Manual candidate execution must use
the selected PR branch at its exact current SHA, with read-only permissions;
never dispatch on main and then execute an unreviewed PR checkout.

Request full PR integration by the explicit **Ready for review** transition.
Only its exact synthetic-merge **ci-verdict** supplies the required PR
qualification; a fast build or a manual/scheduled regression does not replace
it. After a relevant head/base change, qualify the new candidate explicitly.
Labels select compatible legacy delivery profiles only at that transition and
never trigger work themselves. Keep existing independent integration coverage
and physical acceptance obligations. For the NW-55 candidate, also consult
[the current job ownership and deadline amendment](docs/ci-routing.md#nw-55-parallel-native-and-windows-harness-candidate)
and its [qualification boundary](docs/ci/design-contract.md#nw-55-parallel-native-candidate).
These candidate instructions do not self-adopt or replace exact-head review. Main updates own the separate production
downloads, with FHD, QHD and UHD in each demo package. Apply the adoption rule
below; this amendment does not qualify itself or alter historical results.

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
