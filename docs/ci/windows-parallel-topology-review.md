# NW-54 — four Windows owners, deduplication and parallel topology R2 proposal

Status: INVESTIGATE / DESIGN SPIKE. Owner requested optimization of all four
owners and an audit of duplication before additional activation. The existing
R1 BUILD-only approval is not full R2 workflow approval. This packet is for
independent Astra/Sol DESIGN review; no workflow/receipt/admission changes,
no dispatch, no claims of measured speedup. It deliberately references the
actual NW-55 candidate, not the obsolete #214 stock fingerprint.

## Evidence

[CI #1494](https://github.com/Bateriusz/nodewerk/actions/runs/48965028109):
production 2463 s, authoring 2095 s, release-samples 1833 s, residual native
892 s. [#1495](https://github.com/Bateriusz/nodewerk/actions/runs/48968616607):
1957, 1401, 1482, 1070 s respectively, all four PASS; overall red due to NW55
start004 guard and channels15 censored preparation. #1495 exact f82df2c,
tree b2913d699c7206e09dcb226b3d8cedfbad619026, run attempt 1; full dispatch,
delivery none, seven native targets, thirteen release samples. Not matched
green qualification. The existing NW55 changes already split raster and
Windows Python control owners; retain those. Do not select a fixed elapsed
target from these different runs.

## Deduplication first

* Current `release_inputs.py` already verifies the canonical MSVC release
  template and two shader headers; retain **one early producer** and use
  immutable exact-source transfer to all compatible consumers. No foreign
  CMakeCache, mutable Ninja build directory or object cache. Every Windows
  host must activate and verify its local exact pinned tools.
* Capability-probe and local-capability-probe are mutually exclusive in
  the ordinary full route; retain early GPU producer, do not build both.
  Keep both independent GPU A/B builds; compare unchanged output identities.
* `package_one` uses `shared-pinned-ninja` with mutable per-film generated
  resources. Preserve serial builds inside each shard, one local configure/
  reusable object build; shard across runner boundaries, never concurrently
  write the same build root. Bunt and Theta share `reader_cache` inside
  the same shard. Joint native proof remains independent and required.
* NW55 already shares exact reader and digest CLI to start004/channels15.
  A digest-only helper could be shared more widely only after mapping its
  source closure, compiler/configuration, toolchain digest, PE ABI,
  existing golden field-digest validation, and all independent build
  requirements. Do not substitute clang-cl dev binaries for MSVC LTCG,
  generic for frozen, or reuse independently required rebuilds.
* The compiler invokes `query_dxc_version` before compilation and again
  inside `compile_generated_shader` for every shader. This is a candidate
  redundant process launch, not yet measured overhead. Any reuse must
  remain scoped to an immutable exact executable and dependent DLL/tool
  identity and preserve pin/mutation negatives; do not globally memoize
  by path or relax real-DXC validation. Existing ShaderCache keys bind
  semantic digest and profile/settings; cross-graph equivalence cannot be
  inferred from an equal HLSL hash or force-hit a cached shader.
* Legacy portable and raster steps remain for authenticated historical
  delivery; they are conditionally skipped in the current graph, not
  duplicated active work. Keep distinct authoring/runtime/production and
  physical correctness contracts. Independent A/B, negative, different
  toolchains and SDK closures are not removable redundancy.

## Proposed scheduling and exact ownership

The executable offline `windows_parallel_topology.py` and
`ci/windows-parallel-topology-fixture.v1.json` bind the actual #1495
workflow and Windows composite by Git blob and assign every one of the
189 YAML steps of the four owners exactly once to a logical responsibility.
They produce a logical dependency/partition proposal, not runnable YAML
or an authenticated CI plan. Current comprehensive ordinary workload only;
unfamiliar or historical/NW23 routes need a separately reviewed mapping.
Exact source bytes are mandatory for the CLI. Keep each original condition;
all selected jobs and the independently reconstructed full role inventory
remain required by ci-verdict.

* Production: early release template; independent canonical, target
  shards, independent whole 1440p readback, Cube (preserve shared profile
  build), inspection and conditional ray diagnostics. Retain NW23 and
  historical explicit delivery on the old route until full equivalence.
  Existing native 2x2 worker/Ninja policy remains the control. A target
  belongs to exactly one shard and owns both independent arms. Aggregate
  independently checks all seven selected targets, exact A/B inventory,
  package/PE and source closure before emitting native-common.
* Authoring: raster/public profiles, Studio NW08, reconstruction NW17,
  geometry NW08A, compact NW10. Each receives only the release inputs it
  actually needs; compact additionally needs the canonical producer.
  Studio local build and real GUI proofs stay together. Preserve NW10
  ledger, negative controls and legacy compact delivery. Every required
  subowner gets exact-source receipt and unique profile/failure artifacts.
* Release samples: partition planner-selected slugs; co-locate Bunt mixed
  and Theta to keep current reader reuse. Each shard uses its own
  fresh worktree, output, one shared local build, and all original
  native proofs for its selected samples. Independent final verifier
  reassembles the exact ordinary ZIP/native-proof inventory by slug,
  rejecting duplicate, stale, unselected, tampered, missing or failed
  shard. Do not share mutable build state or lose native readbacks.
* Residual native: independent GPU/capability (retain both rebuilds),
  generated NW05/NW09 runtime inputs, NW01 BuildChecks + residual Python
  harness and bootstrap (retain same-host NW51 custody), Work Graphs,
  isolated NW45. Preserve existing NW55 raster and Python shards.
  Change early readiness ownership in wait_oracle, not just YAML names.
  Film uses exact GPU probe or local fallback. No WARP concurrency on a
  single runner; no product proof declared based on timing.

Candidate initial contrasts: production 2/3/4 nonempty shards and samples
2/4/8 with Bunt/Theta affinity, fixed existing per-runner control first;
then compare feasible worker/Ninja contrasts according to the existing
NW54 capacity policy. The model reduces requested to nonempty effective
shards (records both); unit-count default is a design seed, not measured
load. Use actual measured per-target/shard cost and runner capacity for
the final balancing. No final shard count or duration selected.

## Before workflow implementation

Independent review the exact topology and source/step catalogue. Confirm
early-readiness dependency versus actual job-end wait, same-run attempt
artifact IDs/archive and payload hashes, role/shard/variant namespace,
actual GitHub static producer output link, immutable local inputs and
exact independently verified union. Need real small Windows fixture
success and negative custody controls; verify all old conditions and
current plan/receipt semantics; keep historical deliveries unchanged.
Integrate/reconcile #214 and #221 first, then adapt existing R1 fixtures
to the adopted source (do not simply change a hash to approve new code).
Bound available Windows concurrency and cost; record wall/runner-minutes,
queue/provisioning/cache/CPU/RAM and complete qualified control.
No full implementation PROCEED or MEASURE activation follows from this
offline module. See existing NW54 issue #216 and Draft #217.

The review fixture is also byte-pinned. The #1495 dispatch does not select
the PR-only ray diagnostic; it remains a conditional responsibility for
future PR routing. The logical graph includes both generated/GPU readiness
owners and all unchanged selected portable/CPU/raster gates. These are
logical availability edges, not permission to change Actions `needs` or
eliminate the existing independent readiness and receipt checks.
