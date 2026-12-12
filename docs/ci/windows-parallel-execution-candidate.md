# NW-54 R2 execution candidate — all four owners

Owner requested a single implementation pass. This increment is a **non-activating
candidate**, not a selected or authorized CI graph. The reviewed NW-55
head e355288 is the reference source; the existing NW-54 R1 BUILD-only
decision and MEASURE HOLD remain in force. No stock workflow change.

- `windows-parallel-runner-recipes.v1.json` contains actual unchanged
  executable step bodies for all 189 original steps, grouped by the R2
  topology (production template/canonical/targets/readback/Cube/inspection,
  authoring raster/Studio/reconstruction/geometry/compact, release samples,
  native GPU/generated/BuildChecks/Work Graphs/isolated wall). It binds the
  exact e355288 workflow and Windows action. Historical steps remain
  explicit, not treated as ordinary work.
- `windows_parallel_execute.py` implements planner-derived bounded
  partition views, actual original native target and release-sample
  producer calls, variant/attempt/input-bound shard manifests, strict
  duplicate/missing/foreign union checks and full ordinary stock verifier
  calls before publishing the reconstructed aggregate. Never publish a
  reduced plan as the authenticated plan. Bunt/Theta retain reader affinity.
  The sample producer retains serial shared local Ninja reuse. Native
  producer uses existing resource admission; requests are not observed
  allocations. Distinct worker/shard combinations can be described without
  presupposing a winning count. No mutable cross-runner build cache.
- Stock steps for the other independent owners are retained verbatim as
  runner recipes, not claimed to be a complete wired Actions graph.

Outstanding: static reusable call-site/output and current-attempt immutable
archive custody, actual Actions job graph and dependency/receipt changes
(including the generated launcher shared with BuildChecks, NW51 historical
same-host constraints, early readiness owners and all conditional scopes),
multi-variant end-to-end equivalence and capacity/measurement. Do not use
the local assembly CLI as a substitute for these authorities. The ordinary
CI still uses the stock graph; no latency improvement is established.
No activation, rebase or parent merge in this commit. R2 independent
DESIGN approval and coordinator decision remain outstanding.

The local shard manifest rejects Windows path aliases, reserved device names,
and malformed JSON. The native aggregate rebuilds the registry in the full
plan's original order and verifies each shard before the complete verifier.
The candidate's local tests do not establish native or hosted behavior.
