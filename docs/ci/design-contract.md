# Nodewerk CI design contract and lessons

This is the controlling technical contract for designing, changing or reviewing
any Nodewerk CI-facing validation, including a test or proof added to an
existing workflow. The unified adaptive policy and NW-56 governance supersede
conflicting historical scheduling and demo-gate examples; historical evidence
is not rewritten. The engineering process owns authorization and review.
Follow the [preflight checklist](preflight.md), the
[impact map](../../ci/impact-map.v1.json), the
[test ownership catalog](../../ci/test-ownership.v1.json), and
[ADR 0011](../architecture/0011-product-ci.md). A green software or WARP result
is not physical evidence. Do not use CI as an unbounded diagnostic loop.

## Execution cadence and result meaning

Follow the [workflow responsibility matrix](../ci-routing.md) and
[separation decision](workflow-separation.md). Ordinary PR updates run one
cached Windows **PR Build** for the real compiler, player and Studio. Keep
its `pr-build` result distinct from **ci-verdict**. Full portable engine collection,
selected reusable native/negative/runtime checks belong to explicitly
requested integration. Demo-specific production readbacks are explicit
validation only under the demo validation lifecycle below.

Only the PR `ready_for_review` event starts required PR integration. Ordinary
open/synchronize and unrelated labels must not create even a skipped
`ci-verdict`. A compatible legacy `deliver:<profile>` label is input to that
explicit transition, not a trigger; reject conflicting or unknown delivery
profiles before work. Keep manual and scheduled regressions distinct from the
PR-associated check. Before integration, verify the successful receipt against
current head/base/tested merge/tree. A stale green result does not qualify
new source, and a fast build cannot discharge missing integration.

Focused tests, general diagnostics, qualification artifacts and RTX artifacts
are separate explicit workflows. Focused selectors are existing pytest paths
or node IDs, passed as data, with nonempty collection and normal exit handling.
Candidate execution must authenticate an open same-repository PR targeting
main and require its current branch/head to equal the selected workflow
branch/SHA before checkout and cache setup. Use read-only permissions, no
persisted credentials and the branch's cache context; never execute PR code
after a main-context dispatch. New candidate delivery receipts name their own
source, workflow, run, attempt and role. Historical `qualified_run` redelivery
keeps its existing exact synthetic-merge/attempt verifier and is not broadened
to generic dispatch results.

Main updates own shipping production distribution. Each registered shipping native
demo, Cube and non-fixture editable sample has one independently verified
download containing FHD 1920x1080, QHD 2560x1440 and UHD 3840x2160. Neutral fixture-only
samples remain in engine integration when their claims are selected; authored
fixtures remain explicit qualification only. A demo's three profiles share
its build owner and reusable configuration; independent native A/B obligations
still require separate builds. Independently regenerate derived inputs and
the explicit extent projection, reopen and re-lower every delivered profile,
and verify source/package/PE closure before publication. Keep the new
`production-distribution.v2` shipping role separate from historical FHD
qualification. Check that the selected source is still current main before
transferring inputs, starting expensive verification and publishing. Scope
workflow concurrency to the source and shard concurrency to source/demo.
After exact current-main and merged-PR admission, retire only older active
production push run numbers of the same workflow/main branch (reruns retain
their original number). Recheck freshness before cancellation; never cancel a
newer push or use global cross-source concurrency. Retain independently
verified peers if a different demo fails, and leave the overall failed run red.
Offline shipping
does not claim visual fidelity, audible synchronization or hardware performance.

NW-57 manual Production Demos reuses the same planner, native export owners
and independent verification. Authenticate the open same-repository PR/base/
branch/full head before checkout; repeat freshness before build, transfer,
verification and upload. Derive the closed, nonempty demo/extent selection
from the exact dispatch and selected checkout in each owner. Main keeps its
original full catalog and three-resolution role. Candidate role and artifact
names include PR/source/ref/run/attempt and selected extents. No integration,
physical, or shipping approval follows from candidate delivery. Keep its
read-only GITHUB_TOKEN, cache isolation and distinct concurrency scope. Main
retirement runs only in the main-push `plan` job through that job's scoped
workflow-token `actions: write` permission; candidate jobs remain read-only.
Before adoption, verify the effective workflow permission and denial of
retirement from candidate contexts. No separate environment or App is part
of this route; see the [NW-57 authority and rollout contract](nw57-delivery.md).
Main Studio delivery is an independent job chain of the same Production Demos
workflow: one portable Windows producer, separate Linux exact-source/archive/
upstream verification, then an immutable run/attempt-bound Actions artifact.
No candidate can enter that chain. No external storage, release credentials,
mutable index or promotion job. Only the verified artifact is the download;
retain redistribution/clean-host acceptance and separate physical evidence.
See the [NW-57 delivery contract](nw57-delivery.md#main-studio-delivery).

Preserve the current hash-verified portable tool cache and exact preinstalled
MSVC/LLVM selection. Each current hosted runner detects its own effective CPU
allocation before native builds. Export the detected count as
`CMAKE_BUILD_PARALLEL_LEVEL`, `CTEST_PARALLEL_LEVEL` and `NW_CI_CPU_SLOTS`.
Ordinary PR Build, production, native export and film builds are adaptive;
numeric worker/inner-job pairs are explicit benchmarks or authenticated
historical compatibility only. Bound nested build and linker work by effective
CPU and observed RAM. Nested pytest children receive one build slot. Keep
contentious WARP and shared-state captures serial per host. Runner count is a
separate scheduling decision, never the number of vCPUs on one VM.

### CI design and change admission

CI is shared infrastructure and must minimize time to trustworthy evidence
and total runner work, not maximize the number of jobs or checks.

**Controlling rule: design independent CI work to run in parallel at the
earliest safe point. Justify every material retained serialization by a real
dependency, resource bound or isolation/evidence contract.** This applies to
workflows, jobs, steps and runner placement, and equally to operations inside
scripts and subprocesses, CMake/Ninja target graphs, compiler and LTCG/link
threads, shader/package compilation, parameterized tests, setup and multi-stage
proofs inside a single pytest node. This rule covers all affected current-source
automatic and manual routes, including diagnostic, qualification, RTX and
postmerge production work. Trace reusable workflow inputs to actual commands:
a delivery profile defines selected evidence, not an exemption from adaptive
scheduling. Legacy execution is retained only where required for compatible
older sources or historical contracts, or justified by actual isolation and
dependencies. A serial fallback for unclassified work is safe containment,
not permission to stop designing an isolated solution.
Do not parallelize ordered state transitions, independent reproducibility
arms through a shared mutable cache, or contentious WARP captures on one host.

Before adding or changing CI-facing validation, including an otherwise
Standard task, the author and coordinator must inspect the current shared
mechanisms and [focused-test reference and qualification status](#focused-test-reference-and-qualification-status).
Consult the actual implementation on the current base, not an old PR snippet.
Record a proportionate dependency/resource/reuse analysis in the existing task
design or acceptance note. An ordinary regression using an existing isolated
route needs only a short justification; no new governance review is imposed.
Changes to CI architecture, ownership, scheduling, resource policy, required
coverage, evidence contracts or governance follow the engineering process
High-risk route, with independent review and coordinated single-writer
ownership of shared files.

Audit affected automatic and explicit routes, first-failure and phase timings,
and identify each distinct reusable claim, input, output, owner and consumer.
Remove avoidable setup, build/link, shader, test and transfer duplication
before increasing concurrency. Reuse shared command definitions, the
minimum pinned toolchain, compatible build targets/configurations, verified
immutable same-attempt inputs and reviewed evidence transfers. A genuinely
independent build, negative control or authenticated proof role is not
redundant. Never share foreign CMake/object trees, concurrently write a
mutable cache, or reuse previous-head or previous-attempt proof.

Draw the actual dependency graph to target/subprocess/proof-phase level.
Combine compatible same-tree targets under one build invocation. Schedule
disjoint independent roots with the existing bounded scheduler, process
isolation, measured CPU/RAM limits and coordinated outer workers/inner
compiler/link slots. Begin consumers as soon as the exact prerequisite is
authenticated; do not introduce unnecessary global barriers. Split an owner
only if independence and expected critical-path gain justify queue,
provisioning and transfer cost. Every selected mandatory test executes
exactly once apart from deliberately distinct predicates/arms.

Use the generic reviewed extension mechanism in the
[disposable focused-test lifecycle](#disposable-focused-test-lifecycle-nw-56).
Do not add per-demo, per-task, per-agent or selector-specific workflow forks,
arbitrary commands as dispatch inputs, copied scheduler/runner helpers,
permanent benchmark matrices or duplicate diagnostic lanes. Reuse the
existing focused/diagnostic/qualification interfaces and attempt reports.
Implement a coherent justified target design, not overlapping permanent
experiments; record assumptions and validate them on the actual hosted graph.

Independent DESIGN (where required) and FINAL reviewers must examine the
dependency/resource/reuse analysis and actual implementation, including
avoidable serialization and duplicated work, tool/setup necessity, target
and link budgets, isolation, deadlines/retirement, exact results and artifact
custody. Material unresolved architecture findings block approval; do not
approve solely because a job is green. Use the existing review record and
[preflight](preflight.md), not a new sign-off or approval registry.

### Deadlines, observability and failure handling

Specify independent, workload-appropriate budgets for expensive jobs, phases
and child commands, including artifact waits, setup and cleanup where those
belong to the operation. Record the budget and its basis, measured work and
remaining outer allowance; an outer job timeout is a containment backstop,
not the only deadline. A stage budget starts at that stage, not while an
unrelated predecessor is running. Distinguish provisioning/queue latency,
CPU-bound build/link, transfer, process startup, capture/readback and cleanup.
Do not impose a universal per-demo timeout or infer a shipping deadline from
shared-host WARP speed. Keep runtime fence/lifecycle semantics separate from
CI containment.

Emit live console markers for start, finish, elapsed time, failure and timeout
of expensive phases and the actual failing command/exit code. Stream useful
progress of long-running child commands; a post-run summary or artifact alone
is insufficient. On timeout, identify and retire the owned child process tree
where applicable, preserve bounded evidence and the first causal failure, and
do not certify partial work. Do not increase a shipping timeout, suppress a
required failure, silently skip coverage, or retry unchanged CI to obtain
green. Retry only an evidenced transient with the same exact authenticated
inputs within its declared budget, or rerun after a targeted correction.

Use the non-gating `ci-performance` attempt report and existing job/step
logs to compare equivalent source/plan/runner/toolchain/cache conditions.
Record queue-inclusive wall time, critical path, setup, actual stage duration,
runner-minutes and observed CPU/RAM/worker counts, including actual overlap,
cache/runner variability and remaining bottlenecks. Do not prescribe fixed
pipeline execution-time goals, mandatory wall-clock performance thresholds
or minimum percentage speedups. Justified work/cleanup/transfer deadlines
remain mandatory failure-containment controls, not optimization targets.
Report observed before/after results and uncertainty; do not claim speedup
from offline inspection, fewer YAML lines or an unobserved run.

For current Production Demos, the common Release template and canonical graph
digest helper are one authenticated preparation per run. The producer retains
only immutable inputs and their measured configuration signature; consumers
install them into private scratch roots and repeat local tool, hash and golden
vector checks before independent arms run. The catalog fan-out may admit all
current disjoint demo owners at once within the GitHub concurrency budget. A
known fixed wave smaller than the catalog is not a resource bound and must not
be kept by default. Manual current-source diagnostics follow the same adaptive
owned-build rule as PR Build rather than the legacy serial command list.
Current Windows integration likewise separates GPU/capability production,
generated-runtime production and the neutral/proof owner. Readiness jobs
depend on the exact producer for their own input and attest its immutable
upload promptly. Only the canonical mid-job upload may require residual polling
after the GPU input producer completes. Never reclassify a known terminal
producer as undiscovered: the first-attempt discovery and terminal/archive
propagation windows also bound API retries and cannot reset on disappearance.
An unrelated NW-07 diagnostic failure remains final-verdict material but
cannot invalidate a canonical upload by failing its producer. Timing tools
must identify a single authenticated marker owner in the applicable historical
or split layout, join a single plan, and distinguish queue time from execution.
Supported historical explicit deliveries retain a legacy combined producer
because their reviewed planners predate the split.

## Portable pytest capacity and qualification

This policy takes effect after independent final review, applicable green CI,
explicit owner acceptance of the final revision, and integration into `main`
under the [engineering process](../engineering-process.md#adoption-and-applicability).

- **Size the eligible Linux pools to the runner allocation.** The current
  Linux portable shards, PR Focused Tests and docs-only planner checks each
  start exactly one worker per available CPU core; the controller does not
  count. Use reliable physical-core topology only for CPUs actually allocated
  to the process. If physical topology is opaque, use and label assigned
  vCPU capacity. Intersect process affinity and effective quota limits,
  including Linux cgroup ancestry. Round positive fractional capacity down
  to whole slots, with a minimum of one. Record the detected limit, method,
  topology or its limitations, CPU model where available, selected worker
  count and observed workers. Do not hard-code a count or silently substitute
  host capacity or serial execution when reliable allocation cannot be
  established. Only authenticated top-level hosted entry points enable the
  full pool; local helpers and nested probes remain bounded.
- **Use the same effective capacity on Windows.** The current single-group
  hosted detector observes the process affinity mask and visible Job Object
  CPU rate twice, intersects hard quota with assigned logical CPUs, and
  rejects unsupported or changing observations instead of guessing one slot.
  Windows CPU rate and topology visibility are limited to the reported
  process/group and visible job; arbitrary nested parent jobs, CPU-set and
  multi-group configurations require separate qualification before claiming
  effective allocation. Two reviewed independent harness shards use exactly
  the detected worker count and the same strict xdist collection/result audit
  as Linux. The reviewed focused workload registry also admits isolated
  Windows CPU-only, harness and native selections through the shared
  dispatcher (subject to exact input guards and actual qualification).
  Unclassified focused/residual native tests and shared-toolchain/WARP
  operations retain their conservative serial owner until proven isolated;
  independent build subprocesses within those owners must still use the
  available runner budget where safe. Serial fallback is containment, not
  the default design objective. Keep the failed NW-53 Windows observation
  and obtain fresh hosted worker-count/isolation receipts before accepting a
  new route.
- **Shard the work, not the engine coverage.** Collect and assign a functional
  owner to every node, including new and parameterized nodes. The explicit
  [demo validation policy](../../ci/demo-validation.v1.json) records exact
  on-demand functions/nodes, optional sample test modules and retired reviewed
  node identities with reasons. The required engine inventory must be disjoint;
  every retired required node must still collect. New tests default to mandatory.
  Recompute the complete ownership, deferred inventory and the exact complement
  partition independently using the source and reviewed balancing inputs;
  duration hints never select or exclude tests. Only the neutral capability
  checker is anchored to a fixed role. The four retained wire-family nodes
  are co-located by the same weighted planner to compile their identical
  public C++ reader once in a fresh controller-owned scratch root. Their
  mutable package paths and pytest executions remain independent. Publication
  is locked, fail-closed and hash-checked; no persistent cache or foreign
  attempt reuse. Initial weights split a measured parent duration and are
  estimates until individual hosted timings exist. Exact Debris master
  chronology, terminal source and authored mutation tests are explicit
  reproduction checks; neutral retained bank and source replay controls,
  stale table header and cross-light shadow negatives remain mandatory.
  Existing portable role names are compatibility identities,
  not demo ownership. Workers may repeat collection, but every mandatory engine
  node must execute exactly once, with complete parent reports
  and separately audited subtests. Reject empty, missing, duplicate,
  unexpected, retried and partial results, worker crashes and any skip
  outside the reviewed platform allowance. Preserve JUnit and independently
  checked collection/outcome evidence. Isolate mutable state and nested tool
  pools; share only authenticated immutable data. A required hosted binary
  must be built and verified by its declared owner. For NW-06, run the fresh
  C++ capability checker on the owning shard and verify its actual output;
  a passing Python fallback is not the selected native result.
- **Keep the portable receipt source- and attempt-bound.** Verify required
  producer states before artifact retrieval and report the causal producer
  failure. Authenticate named roles with immutable IDs from their direct
  producer, current attempt job evidence, exact repository, workflow,
  run/attempt, source/tree/plan, partition and payload digests. Reject
  missing, stale, wrong-role, wrong-attempt or modified evidence even when
  siblings pass. The independent rollup checks a disjoint and complete
  union of results and emits completion only after all portable roles pass.
  The final `ci-verdict` independently checks the attempt-bound portable
  receipt for current topology. An older authorized delivery source uses
  its original portable command and verifier only under the explicit
  compatibility rule; a missing marker is not a fallback for new sources.
  The separate historical `qualified_run` route retains its original contract.
- **Measure portable and integration separately.** Compare serial, a
  CPU-sized single job and balanced CPU-sized shards on equivalent source,
  toolchain, runner allocation and coverage. Record worker use, setup,
  queueing, critical paths, runner-minutes, cache outcomes and CPU/memory
  where measurable. Evaluate actual hosted performance against comparable
  baselines without a prescribed duration or minimum speedup. Do not claim
  a whole-workflow speedup from portable timing alone.

## Hosted and physical verification policy

These rules apply to every product, renderer and output size. Assign each
claim to the environment that can prove it. Keep three kinds of evidence
separate:

1. **Production export.** Hosted production CI must build the complete
   authored packages and executables for every product the plan
   selects. Independently validate the delivered bytes against the exact
   source, plan and toolchain, including the applicable semantic, capability,
   fallback and negative controls. A smaller execution fixture is not the
   production artifact. The explicit distribution projection may change only
   the declared output extent/work profile and dimensions for FHD/QHD/UHD;
   preserve authored scene, schedule, score and other semantic content.
2. **Hosted functional execution.** Use a bounded, deterministic witness on
   the actual supported hosted path (including software rendering where
   applicable). Exercise the contract in question: run the relevant operations
   and lifecycle, check output or readback against an independent expectation,
   and show that the relevant failure control is rejected. An unrelated small
   dispatch, successful compile or zero exit alone is not a witness. Mandatory
   hosted execution must not normally render a full production scene at its
   delivery resolution. Keep supported headless, offscreen, geometry,
   presentation-contract and audio-data checks; do not require a physical
   display, scanout, audio device or unavailable hardware feature to pass them.
3. **Physical qualification.** Full native product image/parity, actual
   driver-dependent RTX/DXR/DLSS behavior, physical presentation and audible
   playback, and rendering performance require evidence from the appropriate
   physical role **when those claims are made**. Bind the exact artifact,
   adapter, driver, environment and measurement to the claim as specified in
   the [physical validation playbook](../physical-validation-playbook.md).
   Preserve RTX 40xx/50xx compatibility and existing owner acceptance gates.
   A hosted pass does not satisfy an outstanding hardware gate; do not create
   a hardware gate for unrelated changes.

### NW-11 specialized execution — owner-approved allocation

For current integration and current GPU artifact delivery, select the
source-bound `physical-required-v1` NW-11 policy when `gpu-runtime` is
required. Preserve both independent native builds, the real complete
canonical package, specialized DXIL, PE and dependency verification,
capability/unsupported/negative contracts and the four serial Common/fallback
command smoke launches. These existing smoke launches establish bounded
command retirement, not image fidelity or a physical result. A failed
required Common/fallback launch remains red. The legacy optional loop
remains only for authenticated older sources whose plans predate this
allocation.

Do not execute the full FHD NW-11 Mesh Shader or inline DXR production
paths on hosted CPU CI. Record both roles explicitly as
`NOT_RUN/PHYSICAL_REQUIRED`, never PASS or UNSUPPORTED. Both independently
built and inspected specialized executables must exist before disposition;
the final verdict requires both job outputs as well as the ordinary
exact-source completion receipt. Preserve original full-size packages,
both independent GPU validation bundles, their offline verification and
existing physical collection/verification tools. Actual optional capability,
specialized command execution, image correctness and applicable performance
remain physical obligations on eligible RTX hardware when claimed. A green
hosted verdict does not close an applicable hardware gate.

This is the narrow role transfer authorized by the owner in #222, applying
the earlier NW-48/NW-49 rules and NW-52 (#177) allocation. The retained
Common/fallback smoke is not the independent selected-adapter/image
qualification proposed in #179; do not claim that broader work complete.
Preserve the first failure in CI #1502 (run 49031958693, gpu-runtime
150819694498, ExecutionFenceTimeout) without claiming the driver-level
cause is known. No runtime timeout change, new workflow, or physical dispatch.

### Neutral NW-17 source binding

Each of the three ordinary reconstruction delivery modes is independently
re-lowered from the neutral source around the already validated DXIL, including
the optional guide. Compare complete typed package bytes, ordinary shader
source/role metadata and source-derived cue semantics. This is offline
verification, not another native executable build or a proof that retained
DXIL executes correctly on physical RTX. The existing bounded Common
readback must identify the actual selected adapter and retire the exact
loaded package's command stream; it remains distinct from the FHD delivery.

### Scheduling independent CI work

On the split compact owner, configure and build its independent decoder-on
template and package fixture before waiting for authenticated canonical and
release-template inputs. Do not execute exports, package comparisons or
linker controls until the required immutable inputs have been verified.
Current ordinary NW-01 BuildChecks keep qualification routing but schedule all
six independent Clang/MSVC Release A/B and Debug fixture builds in one
CPU/RAM-bounded pool. Build only the three actual NW-01 proof targets:
empty player, clear/present and compute shader. Preserve both independent
release arms, both debug-symbol checks, shader/PE/ledger and failure-recovery
predicates. The current native raster, runtime-smoke, release and authoring
owners compile their actual engine targets; the native raster owner also
builds the capability checker. Do not infer procedural-player reproducibility
from a default build whose comparator never included that binary.
Compare and write evidence serially from the completed current-attempt
arms; a failed/missing arm cannot be replaced. Historical and physical checks
retain the original default-target route. Do not share independent arm caches
or build trees.

The same measured pool schedules independent NW-11 build roots, the generic
and frozen package fixtures, and private build-only NW-05/NW-09 runtime
inputs. The runtime pool requires all four exact pytest results and both
independent neutral NW-09 example builds. Build one verified NW-02 digest
helper for the isolated processes; admit it by exact source/hash and the
existing golden checks. Publish the complete unchanged payload before
native runtime execution. Keep WARP
and runtime checks serial in their existing owners. Combine independent
targets in one Ninja invocation when they use the same configuration, rather
than configuring a second build or serializing their target graphs. Keep
release-sample exports serial within their reused resource/configuration tree;
do not duplicate the whole runtime per sample merely to parallelize the loop.
The four bounded closed-section package compilations use disjoint caches,
CPU-partitioned workers and deterministic case order. The six native
readbacks remain sequential, and compilation and capture timing is recorded
separately. No native timeout or physical obligation is relaxed.

When both neutral spatial and bounded closed-section owners are selected,
the plan explicitly selects the observed Clang Debug Common reader from
the spatial owner. Transfer only the executable and evidence metadata,
not reusable CMake state, via its exact same-run/attempt upload ID and
sealed source/tree/plan digest. Before executing, validate the successful
spatial receipt, reader SHA-256, Common-only debug configuration, source
closure and locally pinned tool hashes. The independent final verifier
binds the loft receipt to the transferred binary and rechecks the exact
Git blob inventory rather than assuming raw checkout line endings on
Windows and Linux are identical. A selected transfer
failure is fatal, not an implicit rebuild or retry. A narrow loft plan
without the spatial owner builds the original local Release reader;
explicit historical/full Release qualification always uses its original
independent build. Neutral Common observations do not constitute a Release
or physical qualification.

### Native linking — owner policy

Use one native link per generated executable specialization. Discover the
actual PE imports from that image, finish the canonical manifest, then seal
only its uniquely identified, read-only manifest-binding word. Validate the
exact unchanged PE structure, import closure, hash and ordinary/frozen
embedding contract; reject ambiguous, already sealed, signed or checksummed
images and any change to generated executable semantics after import discovery.
The unbound image rejects startup. Keep the final generated source and package
checks, independent clean-build reproducibility and all dependency/hardening
requirements. Identical deferred source in one private build tree is not
rewritten; Ninja may reuse an unchanged link. Never reuse an independent proof
arm's build directory or substitute a predicted import list.

Ordinary neutral bounded film readbacks use the separate `nw07-ci-fast` preset:
release semantics and security flags, but no link-time optimization. The
specialized exporter only admits that template inside the nonshipping
functional proof scope; release-input transfer refuses it. Real production
exports, native UHD inspection, PE-size/elimination evidence, explicit
qualification and shipping retain the pinned release toolchain and LTCG.
MSVC /TIME is visible in hosted build logs; single-target generated, whole-film and explicitly isolated template/fixture
links receive the parent-assigned build CPU/RAM budget (MSVC /CGTHREADS max 8),
whereas independent multi-target Ninja links (including NW-11) use one
internal backend slot. Whole-film and native audio builds use detected
child allocations rather than hard-coded two-job limits. Existing Clang
ThinLTO builds use bounded backend threads and a private build-tree cache;
never transfer a warm cache between independent proof arms. Do not select
MSVC incremental LTCG for shipping or replace the pinned toolchain based on
an unverified speed assumption; preserve cold production link determinism.
Studio package-host preview compiles the edited graph with the same package
compiler and native admission path, but must not link or embed a standalone
player per edit. Its report explicitly identifies the package-host preview
purpose; inferred package dependencies are not production PE evidence.
Keep the memory budget and runtime checks. Shipping byte ceilings and exact
PE closure remain the responsibility of real standalone exports, including
both GUI/CLI equivalence pairs; embedded-player compatibility still links.

No new benchmark matrix is necessary for these defaults. Compare ordinary CI attempt timing
and actual correctness results before claiming measured acceleration.

### Hosted raster budget — owner policy

Ordinary current-source integration selects the source-bound `bounded-v1`
render policy. A readback is justified only by a reusable functional
predicate; a full authored image, arbitrary timeline sampling, repeated
visual parity, or a physical performance claim is not such a predicate.
Keep the independent positive/negative controls and actual executed native
path; never shrink a production package in order to call it qualified.

| Hosted witness | Required parameters and purpose | Not an ordinary hosted gate |
| --- | --- | --- |
| Native ray/particle readback | 256x144, tick 800, two reflection bounces, 160 steps, two samples, 65+ leaves, particle overlap/depth/order and one-pixel halo; independent reference pixels, exact bytes and stage profile | 2560x1440 full raster (explicit film_readback.py without --bounded) |
| Native history, stable hit order and media | Existing 96x64 history/hit fixtures and bounded media controls, exact lifecycle/precision ticks and independent oracles; retain distinct negative and numeric predicates | Full production temporal/visual parity |
| Neutral raster spatial filter | Four 64x48 tick-0 captures across off, A→B hot, and B cold sessions; independent RGB8 oracle, unchanged INIT bank, stale-A negative, exact hot/cold bytes. Mandatory in the current core raster owner. 120 s total capture phase, 600 s command including cleanup; measure actual cost on hosted CI | Thirty Bunt source/diagnostic/lighting/spatial captures, full source-role replay and twelve-mutant authored proof |
| Studio package-host | Neutral NW07 graph projected to 320x180; start and final legal tick 0/959999; device recreation, stale result rejection, shader recovery, fence/cache reuse and actual GUI readback remain. Shader-edit fixture retains 256x256 | Repeated full-HD neutral preview; no reduction of original export equivalence or production dimensions |
| Closed-section geometry | Real pinned DXC Studio/CLI edit, reopen, restore and byte equivalence; six neutral 96x54 Common captures (taper, offset, thin-offset and live-phase), retaining the original central FHD rays by narrowing camera FOV; independent source/pixel/precision checks, actual adapter and retired schedule, attempt-bound verifier | Eight FHD captures and full whole-film edge/loft qualification; preserve the explicit section_loft_proof.py Windows route and its receipt contract |
| NW13 historical small film | Ordinary integration retains CPU oracle, DXC shader admission, native C++ geometry/audio, independent offline UHD source/package/PE verification and the bounded native engine witness above | Repeated 48x27 hotel-scene fixed-tick, independent-build image parity, scene/history/edit/fallback measurement; preserve the explicit film-small qualification route |

The hosted 256x144 particle controls use the same parameters as the existing
independent portable oracle test. Studio checks the actual captured dimensions;
changing only a UI width/height is not sufficient. The bounded readback is
published as `bounded-engine-readback`, never the historical scalable-raster
qualification role. Offline closed-section and bounded native crop evidence
are separate artifacts; no full native qualification receipt is manufactured. Explicit/historical delivery retains
its original checks. Full-raster evidence remains available for on-demand
requalification, and actual product visual acceptance remains physical RTX.
Any new mandatory capture must document dimensions, tick count, reason for
those parameters and its measured cost; absent a smaller-witness insufficiency
it must not run at a shipping resolution. Measure the new hosted attempt before
claiming a speedup or closing any previously open native/physical predicate.

### Demo validation lifecycle — owner policy

Mandatory hosted CI qualifies the **reusable engine**, not the visual fidelity
of each production. During reproduction, run demo-specific source-reference,
scene, motion, pixel, full-film and performance investigations on demand; use
the eligible physical RTX path for final visual/audio/performance acceptance.
After reproduction is accepted, keep the scripts and exact evidence available
for explicit requalification, but retire their mandatory hosted execution.
This applies to incomplete as well as accepted demos: content investigations
do not block unrelated engine integration.

Keep generic positive/negative operator, compiler, package, lifecycle and
small synthetic runtime contracts, including those discovered while reproducing
a demo. Extract generic predicates from mixed demo tests rather than making
every new production a permanent regression workload. Postmerge hosted Production Demos must
still export the complete unmodified authored FHD/QHD/UHD artifacts with
independent source, package, PE, configuration and inventory verification.
Ordinary current-source integration builds neutral engine fixtures only;
shipping targets remain in the independently verified Production Demos
catalog. No registered native production (including a historical fixture
manifest), Hotel Corridor CPU/inspection oracle, authored Latchkey
reconstruction or Asteroid Tunnel showcase is an ordinary integration
workload. Historical delivery remains opt-in. The bounded film lane builds
one tiny synthetic UHD program with an exact native surface budget, pinned
DXC and ordinary PE link; the native CPU-only checker and independent
source-derived Linux reassembly remain required. Bounded film readbacks
derive their own CPU oracles, so no separate production frame producer or
oracle download is needed. NW-17 uses a neutral FHD graph and synthetic
score, verifies both optional ABI links and the Common fallback, then runs
one small independent Common witness. Neutral sample and lifecycle fixtures
retain their distinct engine claims.

The canonical NW-02 graph digest CLI is built once in the release-template
producer and transferred with its authenticated same-attempt payload. Each
consumer compares local pinned tool facts, verifies the source and helper
SHA-256, copies into its private execution root, runs golden vectors and
checks the executable again; do not share generated player binaries or build
trees between independent clean-build arms. Toolchain qualification (NW-01
clean builds, symbol/closure and recovery checks) runs when its build inputs
change, or on comprehensive/unknown-diff runs; ordinary native and portable
functional checks are still required for their own scopes.

The current candidate native-artifact export uses the shared bounded
scheduler and process containment primitives also used by Production Demos,
not the shipping distribution's artifact owner or receipt format. See
[current native artifact export](#current-native-artifact-export).
Historical delivery/redelivery and exact historical NW-23 comparison keep
their prior contracts. A build or hosted PASS never
constitutes physical acceptance. Require fresh
physical evidence when an affected source, renderer/operator, player, shader,
device/driver or delivery change invalidates the accepted claim; do not make
unrelated engine changes wait for hardware. Preserve historical failed results,
original comparators and evidence; never infer or manufacture a physical PASS.

The owner authorizes retirement from mandatory hosted CI of demo-specific
qualification, without requiring another hosted rendering substitute for
the same product-fidelity claim. This policy supersedes earlier instructions
to keep demo-specific hosted proof gates until an equivalent hosted replacement
is admitted. Generic engine coverage and exact-source production integrity
remain mandatory; explicit historical redelivery retains its original
verification contract. A new demo-specific mandatory gate is not admissible.

### Decide by claim, not by fixture size

For each claim, identify the operation, comparator (including its failure
control), eligible environment and evidence appropriate to that operation:

- **Export and build identity:** retain all selected shipping variants,
  including hardware-specific shaders, packages and standalones. Verify
  exact source/tree/plan, variant inputs and pinned tools against delivered
  PE, embedded package and manifest. Where two independent builds are
  required, verify their separate provenance *and* the specified output
  equality; copying one build into two roles proves neither independence
  nor reproducibility. Retain capability, fallback, malformed and unsupported
  controls. Building a variant does not establish that it ran.
- **Supported hosted operation:** a 48×27 fixture, headless launch, runner
  label or advertised feature bit does not establish eligibility. Establish
  the environment independently of the result under test. For a functional
  execution, verify the actual path and lifecycle; identify the selected
  backend or adapter when the operation uses one. A specialized hosted witness is admissible only on a demonstrated
  eligible route and proves only that route's scoped functionality.
  A planned, independently checked unsupported outcome can satisfy the
  capability-control case only. If required execution unexpectedly reports
  unsupported, produces no trustworthy route receipt, or fails its readback
  or lifecycle check, the required gate is red.
- **Physical operation:** assign driver/device-dependent image determinism,
  native parity, AS/PSO creation and dispatch to an eligible physical role,
  together with presentation, audible playback or hardware timing **when
  claimed**. Bind the exact artifact and role to the actual adapter, driver
  and session. Preserve original first observations and failures before
  repeats. Where required, compare the first A/B bytes exactly; apply the
  original numeric tolerances to the distinct cross-path comparison, and
  each control's own semantic/temporal predicate. Cross-environment byte
  equality is not implicit; retain the independent reference checks.

A mandatory production-scale hosted execution is an exception. Before adopting
one, the author must identify the claim that a smaller representative witness
cannot prove, its evidence owner and checked output. Demonstrate the workload,
functional deadline and failure/stop condition on the intended hosted
environment. Obtain independent design review and record the coordinator's
scoped decision under the [engineering process](../engineering-process.md).
A shared-runner timing is not a production performance target. Do not extend
shipping fence timeouts, reduce production quality, remove coverage or retry
an unchanged failure to force a pass.

These rules do not turn a previous failure green. The owner-approved demo
validation lifecycle governs retirement of demo-specific hosted gates.
Transfers of reusable engine verification responsibility still require a
reviewed replacement proof preserving acceptance obligations. When a CI limitation recurs, the
coordinator and reviewers must consider analogous affected consumers and
prior evidence under the [recurrence rules](../engineering-process.md#stop-narrow-or-escalate);
a similar symptom alone does not establish a shared cause.

### Transferring a claim or stopping a historical investigation

Before changing a gate, map each old obligation to its retained hosted
positive/negative witness and, where needed, a physical operation with the
original comparator and controls. Record applicability, evidence owner,
exact artifact and adapter/driver receipts, independent verifier, and the
outstanding integration or release condition. Keep existing controls until
the equivalent replacement coverage is independently reviewed and the
coordinator records the scoped adoption decision under the applicable owner
authority. This policy alone changes no executable route or gate.

An owner-approved **STOP/NARROW** may end an investigation of a historical
observation on an unsuitable or unqualified proxy without proving its cause.
Record the original failed run and first evidence, known and unknown facts,
the affected claim/environment, unchanged gates, successor responsibility,
and what new evidence would justify reopening. Do not retry merely to
explain the proxy before designing a replacement. No tolerance relaxation,
retroactive PASS, or waiver of a supported failure follows.

| Case | Disposition |
|---|---|
| A CPU-only build exports the selected DXR executable without executing it. | Accept the export claim on pinned tools, verified source/tree/plan, independent artifact and applicable negative evidence. Neither offline builds nor portable schema/receipt checks select a graphics adapter; neither establishes DXR execution. |
| A bounded Common software dispatch retires; its readback matches an independent reference and its negative rejects. | Retain this hosted check. It proves that scoped operation, not physical presentation. |
| A small DXR fixture cannot run on the identified CPU-only route. | Keep export, capability/fallback checks and Common witness; assign the DXR claim to RTX with its applicable physical gate still open. Do not silently skip an existing required check. |
| Required Common dispatch lacks the selected-adapter receipt, or its supported readback fails. | Keep the failure red; matching pixels alone do not authenticate the executed route. A clean physical result cannot replace it. |
| First independent A/B differ, but a repeat matches or Common–DXR is within its tolerance. | Preserve the first failure: neither comparison satisfies exact first A/B equality. Conversely, first A/B equality does not discharge numeric or temporal controls. |
| A physical receipt is missing, stale, from a different artifact/role, unsupported, deferred or failed. | No physical PASS. Do not promote the route or advance an integration/release gate requiring that receipt. |
| [Hotel Corridor #138](https://github.com/Bateriusz/nodewerk/issues/138#issuecomment-7531622993): [#158](https://github.com/Bateriusz/nodewerk/pull/158#issuecomment-7531427192) observed clean captures across 15 ticks on one RTX configuration. | The scoped owner decision ends historical RCA, not the existing gate. The cause remains unknown; this is neither production qualification nor retrospective green. #138 owns concrete replacement coverage; [#154](https://github.com/Bateriusz/nodewerk/issues/154) addresses shared physical evidence custody. |

## Verification responsibilities

| Owner | Required evidence | Explicitly not claimed |
|---|---|---|
| PR Build | Exact PR synthetic merge; pinned cached tools; real compiler, player and Studio outputs; syntax/entry checks and failure propagation | No full test suite, integration verdict, rendering or physical result |
| Focused tests | Authenticated current PR branch/head/base, exact selected existing tests and nonempty collection, actual outcomes, audited workers for admitted isolated workloads, safe current-attempt evidence | No whole-repository coverage or integration approval |
| Planner / portable | Trusted event and exact checkout/merge/tree, dependency roles, complete selected job/test ownership, malformed/unknown inputs; actual schema/compiler/decoder/export tests | No Windows execution or physical result |
| Integration Windows native build | Pinned flags and toolchain, neutral engine fixtures, selected independent reproducibility, native package/PE and runtime predicates. Authored Cube and registered production builds are not ordinary integration gates; compatible explicit historical delivery keeps its original contract. | No demo fidelity, shipping catalog completion or physical result |
| Postmerge production distribution | Exact current-main plan and inputs, all three profiles for each shipping demo, applicable independent builds, independent semantic/package/PE verification and immutable artifact identity | No physical acceptance, PR integration approval or full-resolution hosted raster |
| Windows bounded comparison proof | Reverify exact UHD Common/NWD2/root; on real WARP require forced capability-only Auto fallback, one known small Common dispatch, complete checked readback, fence/lifecycle, real Windows PowerShell 5.1 process regression and bundle verification | Not full-film/production-UHD pixels, actual DXR hardware or performance qualification |
| Other selected Windows roles | Existing authoring, geometry, release closure, Work Graphs, legacy Common/fallback and small film CPU/WARP/feature evidence according to their respective plans | No new proxy for RTX |
| Verdict | Report failed/cancelled/skipped required producers or missing/stale receipts first; verify only expected exact-source payloads from acknowledged producers, fail closed | No failed or missing gate is marked green |
| Physical RTX | Actual driver/device root/PSO/AS creation, ray dispatch, full native parity all cues/cuts/re-entry, playback/audio, paired GPU timings and application pacing on identified adapter/driver/display; retain Common baseline, 40xx/50xx compatibility, current target 5070 Ti | No automatic GPU route promotion; no inference from a synthetic shader or WARP; no raw private archive publication |
| Explicit opt-in | Expensive offline reference/crops, clean-system and physical delivery where justified | Not a mandatory production-resolution CPU rendering requirement |

The workflow must state jobs, dependencies, expected workload, toolchain,
runner caps, artifact/receipt ownership and fail/skip semantics before code.
Cheap negative and preflight checks precede dependent expensive build work.
Parallel lanes that are truly independent must remain independent; an authored
target must neither add a mandatory demo gate nor erase affected engine contracts. Unknown scope fails closed
or selects conservative coverage. A test and its input have named owners; a
docs-only or isolated reference edit does not force unrelated Windows jobs.

Before push use the actual supported commands in a clean checkout: actionlint
and YAML, real collection and exact required inventory, synthetic merge/event,
historical delivery, pinned DXC/C++ build, MSVC /WX and no exceptions, release
imports/ABI, EOL rules, package export/decode, and native/negative fixture tests.
Use real Windows PowerShell 5.1 on hosted Windows before offering an artifact.
If a local platform is unavailable, state that explicitly; prefer cheap hosted
checks as early as dependency correctness permits. Test semantic roles and
artifact pairs, not total lines/steps or a global frozen target count.

Share one pinned configuration/build wherever possible within each owner. Send exact
source/tree/plan/toolchain/profile/input receipts with immutable payloads.
Independently verify them before execution or use. Do not build separately for
each fixture or backend when they can share the configuration; preserve required
independent builds. Do not repeat production export in ordinary integration. Separate demo shards may run in parallel within the stated
runner cap. Ordinary production and comparison are separate release
roles; a later optional-proof failure cannot suppress already qualified
ordinary outputs. If the comparison is selected, a smoke failure is required
red and the qualified comparison ZIP must not upload. Retain only bounded,
sanitized evidence on failure, never an unqualified artifact as a substitute.

The verdict examines the plan and all required producer statuses/receipts
before asking Actions for outputs. Report the failed operation or link to its
exact job/step, not just a downstream missing archive. A successful producer
still requires exact provenance and independent semantic verification of its
artifacts. Do not mask failures with continue-on-error, weaken a proof, extend
a shipping timeout to turn the same result green, or fake receipts.

Record wall/step and critical-path time, runner-minutes, cache outcomes and
resource peaks where measured; distinguish functional deadlines from
performance goals. The historical production/film two-worker observation is evidence for its
old scope, not a current default or a hard budget. Compare exact SHA, plan,
runner, toolchain, worker and Ninja policy; report confounders. Bound worker
times inner Ninja with actual linker threads and memory, avoid concurrent
contentious WARP work on one host. Do not prescribe fixed CI performance
targets; distinguish observed results from containment deadlines. Do not retry
an unchanged red workload as a diagnostic.
Reproduce the minimum actual failure locally or in a narrow named probe with
a hypothesis, discriminating output, stop condition and exact evaluated path.
Only retry evidenced transient work when useful, or follow a correction.

Hardware handoff requires same-head independent Astra/Sol approvals,
green required CI, exact digest-bound stage evidence, and the actual PS5.1
collector test. Use one paired whole-film native bundle and one owner command,
identifying adapter, driver, native extent, backend, hashes, sample clock and
timing source. GPU durations, application Present intervals, and monitor
scanout are different measurements. No promotion without measured parity and
repeatable benefit; no merge without explicit owner approval.

## NW-23 handoff and workload

For the owner-repository `nw23/whole-film-inline-dxr` PR targeting `main`,
the planner validates the actual synthetic merge parents before selecting an
additional `windows-nw23-proof` role. Ordinary production first finishes its
normal publication, including all three selected Cube profiles and any
independently selected native products. It then stages the already exported
UHD package, build metadata/header, and the independently verified three
ordinary profile identities. Comparison preparation, link, software smoke and
collector are all outside that producer. Failure at any of them cannot block
those earlier ordinary artifacts, but it does fail the required comparison
and final verdict.

The proof lane takes the production completion receipt, the same-run immutable
artifact ID and run/attempt/plan/role/content digests before using that input.
It runs one optional executable target, only 19 offline sidecar compiles and
one small offline smoke fixture compile, with no ordinary re-export/links and
no per-cue builds. Pinned Windows setup and configuring that different
compile-flag target occur once on its owner runner. The necessary separate
runner adds queue/setup time to measure; this is not a forecast of the
workflow's critical path or fixed duration. The tiny software dispatch
writes 65,536 known bytes and keeps the original five-second frame/copy
deadlines. Do not extrapolate its speed from the historical UHD timeout.

The verdict checks the planner outcome before using its checkout, then required
job results and exact completion/payload receipts before any download. On
failed selected jobs it tries to cite the original operation and exact job
within a bounded time. It independently authenticates the comparison ZIP and
the actual ordinary PE hashes. Non-NW-23 PRs, pushes and schedules do not
select the proof role. A historical delivery at an explicitly authorized old
source uses that source's exact verifier; before calling it, omit only the
newly introduced comparison row when it truly was not planned and skipped.

## Evidence and retained lessons

| Evidence | Rule retained |
|---|---|
| [Narrow sample run 48513151510](https://github.com/Bateriusz/nodewerk/actions/runs/48513151510), [main run 48508511039](https://github.com/Bateriusz/nodewerk/actions/runs/48508511039) | The sample export took 82 seconds while portable pytest took 1053 seconds; main's critical path also contained 900 seconds of native exports and 528 seconds of readback. Separate build feedback, explicit integration and distribution before tuning workers. Different scopes are not a measured like-for-like speedup. |
| [NW-51 #166](https://github.com/Bateriusz/nodewerk/issues/166), [merged toolchain PR #169](https://github.com/Bateriusz/nodewerk/pull/169) | Preserve verified exact preinstalled compilers and portable cache reuse. Compiler/SDK directories are not distributable build caches; an optimization must not relax source-owned historical toolchain identity. |
| [Hotel transfer #138 / PR #162](https://github.com/Bateriusz/nodewerk/pull/162), [shared RTX support #154 / PR #168](https://github.com/Bateriusz/nodewerk/pull/168), [optional eligibility #160 / PR #163](https://github.com/Bateriusz/nodewerk/pull/163) | These own distinct unfinished proof transfers. Workflow cadence neither completes their native/physical evidence nor retroactively qualifies their first failures. Keep selected integration obligations until each reviewed replacement is adopted. |
| NW-14A [routing finding](https://github.com/Bateriusz/nodewerk/pull/56#issuecomment-7262130802), [lane/contract fixes](https://github.com/Bateriusz/nodewerk/pull/56#issuecomment-7262782478), [hosted baseline](https://github.com/Bateriusz/nodewerk/pull/56#issuecomment-7263025672) | Check mixed shared/product edits, rehashed plan forgery, legacy delivery and exact relative artifact verification. Preserve real native tests and remove unrelated waits without centralizing independent lanes. |
| NW-15A [MSVC/portable build](https://github.com/Bateriusz/nodewerk/actions/runs/46539067489), [incompatible CRT import correction](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7296889989) | Match actual flags and platform closure before publication. Test exception-free Windows compilation, pinned imports/size proof, and clean-checkout line endings. |
| NW-18 [worker cap/result overwrite findings](https://github.com/Bateriusz/nodewerk/pull/65#issuecomment-7311105152), [matched workers](https://github.com/Bateriusz/nodewerk/pull/65#issuecomment-7315958909), [WARP divergence](https://github.com/Bateriusz/nodewerk/pull/65#issuecomment-7317153395) | Pin the helper; do not use ambient MinGW. Separate work/memory caps from outcomes, preserve result ownership and historical CLI, and investigate actual render parity failures rather than accepting a timing gain. |
| NW-19 [obsolete test ID](https://github.com/Bateriusz/nodewerk/pull/66#issuecomment-7322892189), [physical PSO failure](https://github.com/Bateriusz/nodewerk/pull/66#issuecomment-7361983689) | Collect real inventory before expensive lanes. Offline shader compilation cannot qualify hardware pipeline creation. |
| NW-20 [real portable failure](https://github.com/Bateriusz/nodewerk/actions/runs/46901794384/job/143533541414), [historical audio/examples regression](https://github.com/Bateriusz/nodewerk/pull/68#issuecomment-7374836410) | Test numeric/negative-zero invariants and required Node reference, preserve source-age capability selection and historical delivery, and keep whole-film rather than per-scene builds. |
| NW-21 [superseded collector](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7382393814), [actual PS5.1 process regression](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7383269365) | Test actual shell and child exit handling before hardware handoff; avoid rebuilding all scenes for one experiment. |
| NW-22 [unowned test namespace](https://github.com/Bateriusz/nodewerk/pull/72#issuecomment-7381504439), [audition-only route](https://github.com/Bateriusz/nodewerk/pull/72#issuecomment-7381926287) | Declare test/input ownership; isolated audio audition data must not start irrelevant graphics work. |
| NW-23 [setup and test failures](https://github.com/Bateriusz/nodewerk/actions/runs/47451446114), [C4459 /WX](https://github.com/Bateriusz/nodewerk/actions/runs/47455008402/job/145466182325), [WARP timeout](https://github.com/Bateriusz/nodewerk/actions/runs/47507952718/job/145636483533), [same-fence proof](https://github.com/Bateriusz/nodewerk/actions/runs/47511755109/job/145648438399) | Review dependencies and current Windows compiler context. The UHD WARP wait was 5.022 s and the same fence completed 1.015 s later with full readback and retire. That is late completion on one runner, not a cause for all prior failures and not evidence for the earlier physical root error. A required full UHD software frame was the wrong gate; use a bounded functional fixture and keep shipping/physical proof separate. |

For changes in flight, reviewers check both exact code and this contract.
Reviews, measured runtime and any proposed exceptions belong in the PR and
exact artifact evidence; chat history alone is not a persistent instruction.

## Current native artifact export

For authenticated current-source Qualification/RTX artifact candidates whose
plan selects native production, both native export steps in
[`ci.yml`](../../.github/workflows/ci.yml) select the same
[`native_production.py`](../../tools/ci/native_production.py) owned route with
paired automatic allocation. The manual RTX `film-native` profile retains
all selected Full HD CPU crops and the crop-bearing physical handoff. A
build-only native export does not construct an oracle or emit reference
crops. Neither mode runs physical hardware, changes the ordinary integration
complement or substitutes for the exact required ci-verdict.

Prepare and hash the selected graph/song/score once per target. Reuse the
same-attempt authenticated NW-02 digest helper, verifying its private copies
and golden vectors, with distinct CMake, generated-source and shader roots
for each independent Common, Fallback, DXR and DXR-copy export. The
[`runner_budget.py`](../../tools/ci/runner_budget.py) allocator and bounded
Windows process owner run all selected independent export and reference
operations in one pool, without nested pools. Preserve the existing
two-heavy-owner memory ceiling and the measured CPU/RAM envelope. The
current implementation partitions an even admitted slot budget equally
between two workers when at least two slots are available; an odd or
single-slot budget uses one worker to keep independent Ninja/LTCG
configurations identical. This is a resource and reproducibility choice,
not a fixed runner size or performance target. A reference can overlap
an independent build, but its own History-dependent ticks remain ordered.

The current implementation prepares target inputs before admitting the
pool and aggregates after its successful completion. Any material retained
preparation or final verification serialization remains subject to the
earliest-safe rule; do not infer overlap of those phases from arm overlap.
Each child has its own request/result bound to the exact source, tree, plan,
run, attempt, target and task. The first fault retires active peers and
prevents queued work in the export family from starting; retain failed
scratch and causal diagnostics. Compare Common/Fallback and DXR/DXR-copy
exact executable, package, manifest and dependency identities. Assemble
only the complete set in plan order and preserve independent final source,
PE, package, reference and archive verification. Do not equate the
contained command window with measured performance or claim that all
parent-side work is bounded by the child window.

### Observed RTX baseline and qualification status

The [RTX Artifacts run 49107877474, windows-production](https://github.com/Bateriusz/nodewerk/actions/runs/49107877474/job/151060783066)
at source `6bedc27e15585ac4bb442a82414c4e5ecd2355d3` recorded the native export
step at 16m49s: seven selected targets, 28 serial CMake builds (680.766s),
28 configurations (36.107s) and at least 188.885s between the first and last
reported reference ticks per target, summed across targets. The log reported
one legacy worker; individual builds used four Ninja/link slots on that
runner. The job succeeded; the overall run did not qualify. These data
describe the original workload only, not the current candidate's
performance. The replacement at `b2ea5ac0f680bb1e7aa1efba85cf9274dbbc5589`
requires fresh exact-source hosted qualification. Compare equivalent
target/arm/crop counts, actual allocations, overlap, elapsed phases, hashes
and semantic receipts; do not claim a speedup or physical acceptance from
the design or synthetic scheduler controls alone.

## Explicit qualification and Windows harness isolation

The draft-specific NW-55 measurement and containment experiment remains in [PR #221](https://github.com/Bateriusz/nodewerk/pull/221); the additional short/full start004 qualification candidate remains in [PR #219](https://github.com/Bateriusz/nodewerk/pull/219) and the pre-refactor #222 history. Neither adds a mandatory integration gate or an experimental workflow to the unified CI. Older source-bound proof and delivery scripts and historical redelivery retain their original contract; current-source qualification candidates follow the current scheduling policy above. General stage timing, failure attribution, adaptive CPU/RAM budgets and the non-gating attempt report remain part of CI. Do not copy a production-specific measurement or timing envelope into the normal engine contract.

Windows harness isolation is cross-runner: 23 + 12 fixture-control nodes run separately and the residual 10 with native proofs. Preserve exact collection, outcomes, permitted skip, negative controls and JUnit/audit on each owner. New unclassified nodes stay with the residual owner. Preserve the Linux CPU-sized portable execution contract. Measure critical path, queue, provisioning, allocation and runner-minutes before claiming speedup.

### Disposable focused-test lifecycle (NW-56)

PR Focused Tests is a diagnostic environment for the authenticated current
head of one PR, not a second integration suite or a cumulative workload.
Every author starts from the clean adopted shared dispatcher on current
main. Select existing pytest files or node IDs via dispatch data and design
only the validation needed by the task; never add a task-specific workflow,
job, PR condition, hard-coded selector branch or arbitrary command input.
Parallel work, private scratch and dependency graphs inside proof code use
the existing common scheduler and reviewed worker/transfer interfaces.

Classify validation code before publication: durable, reusable engine
regression tests follow the normal test ownership/required inventory route;
general reusable infrastructure changes need the approved High-risk
infrastructure route; one-off proof machinery and configuration remain
disposable. Place temporary validation-only helpers in `tests/pr_focused/`,
`tools/ci/pr_focused/`, `ci/pr-focused/` or `.github/pr-focused/` on the
working branch (select executable pytest nodes through the dispatcher).
Remove all such paths before final qualification. Do not carry another PR's
configuration or proof helpers into a new branch. Use private per-PR,
per-attempt and per-worker scratch, never another task's mutable evidence.

The [shared dispatcher](../../.github/workflows/pr-focused-tests.yml) and
[admission registry](../../ci/focused-workloads.v1.json) are generic, not
per-task configuration. Linux uses CPU-sized audited workers. On Windows,
only exact-node subsets of a reviewed isolation class with unchanged guarded
inputs may select the stock isolated route. The committed registry on the
authenticated PR branch determines classification. A PR can qualify a
genuinely new or revised selected exact-node declaration on its own branch
using the same dispatch parameters. Compare the selected declaration
semantically with its base counterpart (including mode, exact node set and
case-folded input rules). A registry reformat, reorder or unrelated class
change never waives the affected-input fallback for an unchanged class.
Initial adoption may admit new declarations when the base registry is
confirmed absent; an unreadable base is not initial adoption. This is
scheduling and validation, not authorization to merge. Ordinary feature PRs leave the
shared registry unchanged; shared changes use the existing High-risk process.
CPU-only and harness classes skip native provisioning; the harness behavior
opt-in is scoped to the selected execution, including serial fallback where
needed. Native isolation requires the appropriate pinned tools. Unknown,
changed-input (for an unchanged declaration) or cross-class selections use
the conservative authenticated serial path; analyze independent internal
work and pursue reusable isolation where material. Input comparisons cover
transitive inputs, case-insensitive paths and both sides of renames. The
coordinator assigns a single writer for common changes and reviews their
effect on other in-flight PRs.

Record the exact repository/PR/head/base, run/attempt, selectors, allocation,
collection, outcomes and evidence links. Validate output inventory and safe
artifact paths. A source metadata dotfile is transferable only inside an
exact registered tracked editable-source kit, with every member matching its
source Git blob and its path and bytes bound to an enclosing complete
current-attempt seal and successful selected-test receipt. An allowed
basename or resealed altered bytes alone do not admit a file. Exclude Git
metadata and reject other hidden or linked evidence paths. Retain reusable
regressions and durable evidence references when discarding temporary
orchestration. The shared workflow currently
retains focused artifacts for seven days; store required long-lived evidence
through the approved claim-specific evidence route before expiry. A cleanup
commit changes the head: do not inherit stale green results or assert source
equivalence without an independently reviewed explicit contract. Obtain
fresh applicable final-head evidence and exact synthetic-merge ci-verdict.

The author keeps the common dispatcher and registry unchanged for ordinary
feature PRs and removes disposable validation-only paths before final
qualification. Both independent reviewers check the final diff, including
new, renamed or relocated one-off helpers, and verify any shared CI change
is an intentional reusable improvement within the authorized task scope.
The coordinator confirms the prospective merge tree is clean, durable tests
and evidence are retained, and the existing exact-head reviews, ci-verdict
and owner merge authorization are satisfied. This is part of the ordinary
engineering process, not a separate merge check or approval mechanism.
No additional workflow, status check or repository setting is required to
run focused tests or to enforce the focused lifecycle. The existing required
integration checks and branch rules remain unchanged.

### Focused-test reference and qualification status

Inspect these real shared implementations before designing focused validation.
They are reusable building blocks, not code to copy into a new scheduler:

| Need | Existing implementation to inspect |
| --- | --- |
| Exact-source dispatch, minimal setup and selected results | [PR Focused Tests](../../.github/workflows/pr-focused-tests.yml), [development.py](../../tools/ci/development.py), [reviewed workload registry](../../ci/focused-workloads.v1.json) |
| Measured allocation, nested build/link slots and private bounded owners | [runner_budget.py](../../tools/ci/runner_budget.py), [bounded_build.py](../../tools/ci/bounded_build.py), [independent_builds.py](../../tools/ci/independent_builds.py) |
| Exact worker collection, results, scratch and isolation | [portable_xdist.py](../../tools/ci/portable_xdist.py) |
| Verified same-attempt immutable input reuse with independent consumer verification | [common_reader_transfer.py](../../tools/ci/common_reader_transfer.py) |

The runnable NW-56 candidate focused example is
[focused_windows_bounded_build_smoke.py](../../tests/focused_windows_bounded_build_smoke.py).
It contains a bounded real Windows process-control witness (including
failure/retirement) and an independent CPU-only private-worker scratch
control. Select both using the existing workflow, not another workflow:

```sh
gh workflow run pr-focused-tests.yml --ref "$PR_BRANCH" -f pr="$PR_NUMBER" -f source="$PR_HEAD_SHA" -f runner=windows -f tests='["tests/focused_windows_bounded_build_smoke.py::test_explicit_nw56_windows_process_control","tests/focused_windows_bounded_build_smoke.py::test_private_focused_worker_scratch"]'
```

Set the variables to the open same-repository PR's current branch, number
and full head SHA. The two exact selectors admit the CPU-only audited worker
route when the reviewed workload inputs are unchanged or when the selected
workload declaration itself is new/revised compared with base. No native SDK
setup or separate repository approval is needed. The first witness owns a dependent failure/retirement
sequence internally rather than racing ordered operations. Inspect
`focused-receipt.json`, `workers/audit.json`, `workers/junit.xml`, live
command markers and actual cleanup, including exact collection and allocation.
Do not assert that a serial fallback proves worker isolation.

**Observed evidence, not final adoption:** [Linux Focused #17, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/49101734596)
and [Windows Focused #18, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/49101810141)
passed on `c5fb7294430c0940988fd42171a5a5941b1fc63b`. The latter used the
serial dispatcher; [#19, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/49101870308)
failed on that earlier head. These runs do not qualify the current audited
Windows route or a complete optimized native focused proof.

The final canonical example must additionally demonstrate real independent
native build/shader/package preparation with adaptive child/link budgets,
verified immutable input reuse and a justified dependent/exclusive stage,
exact aggregation, live phase timing and bounded failing-child retirement.
Use the building blocks above and the same neutral dispatcher; no new
permanent benchmark or workflow. Record an actual exact-source hosted
run/attempt for each asserted behavior, before/after timings and confounders,
and the two distinct PR workload/cleanup/clean-template acceptance witnesses
required by [NW-56](https://github.com/Bateriusz/nodewerk/issues/223).
The complete canonical example and these hosted acceptance records remain
open until that evidence is obtained. At final adoption, link the accepted
implementation and representative run/attempt here and directly from AGENTS,
the playbook and preflight; do not label the candidate example as fully
qualified or claim measured speedup from the earlier partial observations.

Windows-only focused modules may declare the literal module-level
`NW_CI_REQUIRED_RUNNER = "windows"`. A Linux dispatch selecting such a module
must fail during workload classification before pytest, with the required
runner in the diagnostic. This does not grant parallel-workload admission
or relax the existing rejection of unexpected skips.
