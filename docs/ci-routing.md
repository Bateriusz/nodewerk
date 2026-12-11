# Product CI routing

Before changing workflows or routing, read the [CI design contract](ci/design-contract.md)
and complete the [CI preflight checklist](ci/preflight.md).
The [workflow separation](ci/workflow-separation.md) specifies execution cadence,
source authority, evidence transfers and adoption. [ADR 0011](architecture/0011-product-ci.md)
retains the integration and historical delivery contracts.

| Purpose | Trigger | Evidence and scope |
| --- | --- | --- |
| PR Build | PR open, reopen or synchronize against main | One cached Windows build of native `nodewerkc`, `nw_procedural_image_player` and `nodewerk-studio-preview`; Python syntax/entry checks. `pr-build` establishes buildability. |
| PR Focused Tests | Manual dispatch on the exact current source branch of an open same-repository PR | Existing pytest paths/node IDs on Linux; on Windows, only the [reviewed parallel-safe selectors](../ci/portable-pytest-entrypoints.v1.json). Resource-owned checks retain their named proof route. Parameters are data; results identify selection and source. No bespoke per-PR workflow enters main. |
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
is requested; it does not turn every edit into a full run. Full portable,
native production/readback and other existing selected gates remain in
integration until a separately reviewed equivalent transfer is adopted.
Current portable integration divides the complete collection among audited
shards, sized to each runner's CPU allocation, and requires one exact-source,
same-attempt aggregate. The
[portable pytest contract](ci/design-contract.md#portable-pytest-capacity-and-qualification)
owns the capacity, evidence and historical compatibility rules.
The shared portable payload cache is never a build result.
See the current [impact map](../ci/impact-map.v1.json), [test ownership](../ci/test-ownership.v1.json)
and [reviewed node inventory](../ci/required-portable-nodes.txt) for executable details.
