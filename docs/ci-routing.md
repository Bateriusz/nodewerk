# Product CI routing
Before changing workflows or routing, read the [CI design contract](ci/design-contract.md)
and complete the [CI preflight checklist](ci/preflight.md).
The current integration and delivery procedures are in [ADR 0011](architecture/0011-product-ci.md).
Use the source-bound product plan and **ci-verdict**, not superseded NW-10A job names.
Unknown paths or map failures select the full active set; docs must match the explicit
non-executable allowlist. The shared portable payload cache is never a build result.
See the current [impact map](../ci/impact-map.v1.json), [test ownership](../ci/test-ownership.v1.json)
and [reviewed node inventory](../ci/required-portable-nodes.txt) for executable details.
