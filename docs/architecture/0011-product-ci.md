# ADR 0011: CI owns product contracts, not milestone histories

Original integration implementation base: `f737765aabffae7c6939c351d08933295bf70ef4`, tree
`f43f5be09f34372154c786a1258952661f30c66c`. This supersedes the *workflow topology*
of NW-10A, not historical evidence or hardware adoption decisions.

The [development/integration/delivery separation](../ci/workflow-separation.md)
amends execution cadence from baseline `7577edffcc455b11826f9ccaf5b4a344cf113f13`
without erasing historical evidence. The unified adaptive design in PR #222
supersedes historical fixed worker counts, demo-specific integration gates
and job topology. The NW-56 amendment in PR #225 extends this design with
bounded ownership, early parallelism within individual proofs, the clean
focused dispatcher/lifecycle and source-scoped latest-main production
retirement, subject to the existing adoption and qualification requirements.
It also applies the shared bounded scheduler to current-source native
artifact candidates, including RTX film-native. Historical-source delivery
and immutable redelivery preserve their original claims and compatibility.
The [CI design contract](../ci/design-contract.md), [routing](../ci-routing.md),
[workflow separation](../ci/workflow-separation.md) and
[engineering process](../engineering-process.md) own current policy;
subsequent historical sections record prior observations, not current defaults. Ordinary PR
open/reopen/synchronize events run **PR Build** (`pr-build`) for real compiler,
player and Studio compilation. Explicit PR **Ready for review** starts
`ci.yml` integration on its synthetic merge SHA/tree. Only **ci-verdict**
supplies required PR integration qualification; the fast result does not.
Manual and weekly comprehensive regression remain separate evidence. Main
updates run the new production distribution workflow, not broad integration.
Unknown files or unavailable diffs still select conservative comprehensive
coverage when integration is requested. The verdict consumes native Actions
job outcomes and source-bound receipts. Do not infer a physical PASS from a
hosted export or WARP result.
All CI-facing validation must follow the [CI design contract](../ci/design-contract.md#ci-design-and-change-admission)
and applicable [CI preflight checklist](../ci/preflight.md), including inspection
of the [focused-test reference and its qualification status](../ci/design-contract.md#focused-test-reference-and-qualification-status).
Do not treat historical timing objectives as prescribed CI targets. Focused
validation is dispatched by parameters and its disposable lifecycle is
checked during ordinary engineering review, without an additional gate.

| Family | Portable obligation (complete collection, exact mandatory engine complement) | Additional actual native mode |
|---|---|---|
| Core | Schema, dependency closure, typed graph, compiler, scheduler, host PackagePlayer and capability targets; unique NW01/03/04/05 verifiers | Pinned bootstrap/idempotence, MSVC and clang-cl configurations, failure recovery; genuine Windows harness; real generated NW05/09 PE build and transferred runtime; NW04 native WARP/debug lifecycle |
| Studio | NW08 authoring invariants and ContractsOnly | Generated headers from the primary release configuration; build Studio Debug, run real GUI/CLI equivalence, error recovery and device recreation |
| Canonical | Frozen-host compile, NW07 graph/release invariants | Independent clean A/B templates and exports, PE closure, actual bytes and 262144-byte canonical contract |
| Presentation | Geometry and size policy | Generic/frozen native fixtures; exported aspect cases exercised at three window sizes, not fabricated matrices |
| Compact | Codec, deterministic A/B evidence regeneration, parser, stripping | Decoder-ON and decoder-OFF distinct; shared canonical A/B, intro, packaged decoder fuzz/parity, closure/PE ledger; hardware transfer profiles only on demand |
| GPU | Schema, capability, graph/cost and stripping contracts | Two independently configured variant builds; exact canonical package binding; supported Common/fallback commands; Mesh/Ray execution requires physical evidence for current plans |
| Film | Reusable graph/audio/temporal, neutral package and independent reference predicates | Neutral UHD package/PE/decoder and bounded engine readbacks with independent oracles. Authored demo reference, full-film and fidelity checks are explicit; shipping profiles are verified after merge. Work Graphs remains an isolated non-production experiment |

The GPU and Film rows describe current responsibility, not an assertion that a
particular hosted run selected WARP or executed an optional feature. For
each claim use the [CI eligibility and transfer rules](../ci/design-contract.md#decide-by-claim-not-by-fixture-size).
Small raster size and offline export do not qualify a driver-dependent
physical operation. The owner-authorized demo retirement needs no hosted demo
substitute; moving a reusable engine obligation still needs reviewed replacement.

See `ci/test-ownership.v1.json` for file ownership, the portable collection artifact
for actual node IDs and dispositions, and the workflow's native commands for exact
node/mode selections. Common CUDA/GPU caches or copied VS/CMake directories are
not inputs. Full integration has independent release/canonical/native delivery,
authoring/geometry/compact, release-sample, whole-film, small-film and native-proof
owners, plus selected runtime roles. Use the actual plan for its selected jobs
and count setup and runtime owners separately; the original four-lane count
is historical. A normal development push instead provisions one PR Build owner.
PRs use only hosted machines and read-only repository access. Full toolchain
archives are hash-verified on cache hits as well as downloads. GPU-specific
optional approvals and physical evidence remain separate.
The Work Graphs experiment compiles, runs hosted WARP and stages any explicitly
requested handoff from a detached, pristine worktree at the tested commit and
tree. Core BuildChecks can write benchmark evidence in the shared checkout;
those writes are preserved there but do not enter Work Graphs provenance.

## Development and postmerge production downloads

Edit graph/song/production sources in a Draft PR and use the automatic native
build result for the iteration loop. Request existing focused tests on the
exact current PR branch when needed. Dedicated manual workflows own general
diagnostics, qualification material and RTX packages; preparing any of them
does not imply physical execution or required PR integration success.

When the intended candidate is ready, use the explicit draft-to-ready
transition to request integration. A PR opened directly as ready still needs
that transition. Ordinary updates and labels do not invoke broad integration;
after a relevant head/base change, qualify the changed merge explicitly.
Keep complete collection, the exact mandatory engine complement and selected
native/runtime predicates. Authored demo qualification is explicit; do not
restore historical production-fidelity checks to ordinary integration.

After integration to main, the production workflow plans the registered native
demos, Cube and non-fixture editable release samples at the exact current main.
Each demo has one download containing FHD 1920x1080, QHD 2560x1440 and UHD
3840x2160. It uses the new `production-distribution.v2` shipping role with
independent source/semantic/package/PE verification of every profile; historical
FHD qualification is unchanged. The source must still be current main before
publication. A failed demo leaves the run failed without suppressing peers
that independently qualified. This offline download is not a hardware or
visual-fidelity acceptance receipt.

## Integration artifacts and source authority

An explicitly requested native-only integration plan selects its native release
owner and exports the actual specialized standalone player.
Download `current-production-<tested SHA>` after **ci-verdict** succeeds. Verify
its file hashes against `ci-payload.json`; `build.json` identifies the graph, song,
render extent and independent arms. The ordinary download retains the independently exported Common, Fallback and DXR PE/package/manifest sets. Its `build.json` explicitly reports `native_independent_builds_no_cpu_reference`; it is runnable, but is not a crop-qualified physical handoff. Size for this general production is informational.
Register new native manifests by their production ID in `ci/production-targets.v1.json`. A plan selects every independently edited native target and every consumer of a shared source; comprehensive plans select every registered native program. Each declared graph, song, scene, geometry and additional input is bound by Git blob identity and has an explicit role, including sources under documentation paths (never a docs-only skip). For `graph_authority: imported` final admission regenerates the editable graph from the packaged scene, geometry and manifest and requires exact agreement. For genuinely hand-authored graphs declare `authored-graph-with-reference-only-scene-and-geometry`: then the graph and song are runtime inputs; external scene/geometry and any additional `reference-metadata` are not claimed to affect the executable. Shared infrastructure mixed with any authored edit still tests all affected native programs. Each selected manifest is exported independently in `targets/<production-id>/`; `production-index.json` records all roles and digests. The root launcher is the registered current target when selected, otherwise first by ID. The final job verifies every required target, its pinned sources, each arm and embedded payload rather than trusting a single default player. A full reference run additionally verifies every required crop. New unowned production declarations fail explicitly. Classify non-production example sources as references, not as a new runnable target.

For selected candidate qualification or hardware material, use the dedicated
**Qualification Artifacts** or **RTX Artifacts** workflow on the exact selected
source branch. Candidate mode validates the open same-repository PR, base main,
current branch and full source SHA before execution. Its workflow identity and
receipt are separate from integration. Never dispatch on main and then execute
unreviewed PR code. Before physical handoff, the coordinator still checks exact
required CI, both independent reviews and the applicable artifact/role gates.

For historical/offline redelivery, dispatch **Artifact Delivery** on
trusted main, choose a profile and an exact reviewed commit reachable from main (40 hex characters).
The trusted control checkout rejects revisions that predate the product-CI v1 marker or lack its producer files. For pre-migration sources, use their original run and immutable artifact; do not mix old source with an incompatible verifier.
For the compatible legacy candidate route, select the appropriate
`deliver:<profile>` label before explicitly marking the PR ready for review
(except native CPU reference delivery, below). Adding a label does not start
work; conflicting or unknown delivery labels fail at the explicit transition.
All integration gates for the changed source still apply. After its green
verdict, dispatch Artifact Delivery **on main** with that run ID, profile, and
its **tested synthetic merge SHA** from the plan, not just the topic head. The
trusted job executes no candidate code. It binds API run, attempt, the exact
successful verdict step naming the tested merge SHA and tree, and
same-repository PR parents, streams/verifies each GitHub artifact archive
against its service-issued SHA-256 digest, and links the original immutable
download(s) with a receipt. A new candidate dispatch is not this historical
PR qualification record and cannot be passed off as one.
### Manual native CPU reference

Native production CPU crops are generated only by explicit manual delivery
with `profile=film-native` and no `qualified_run`. Prefer **RTX Artifacts**:
select the exact source branch, pass its full HEAD SHA and the open
same-repository PR number (`pr=0` is reserved for current main). The dispatch
rejects a closed, foreign, moved or mismatched PR before checkout or cache use.
For example, before merging a same-repository PR:

```sh
gh workflow run rtx-artifacts.yml --ref <source-branch> -f source=<full-head-sha> -f pr=<number> -f profile=film-native
```

The historical `artifact-delivery.yml` exact-branch native-reference entry
point remains available with its original source identity contract.

This run rebuilds the same independent arms, generates all planned native Full
HD CPU crops, verifies them, and packages the crop-bearing physical handoff.
Current-source candidates follow the
[native artifact export contract](../ci/design-contract.md#current-native-artifact-export):
one CPU/RAM-limited pool of independently owned exports and reference tasks,
with immutable input reuse and unchanged arm/crop predicates. This is not
postmerge Production Demos distribution.
It does not run physical hardware. Use the resulting revision and tree for
validation; a subsequent source change requires new evidence. PR labels and
ordinary CI do not generate or promote this handoff. A retained historical
`film-native` PR artifact can still be verified through `qualified_run`.

The separate `clean-system` profile can only redeliver an existing qualified NW‑01 **Full** physical campaign for that exact main SHA (current Physical Validation dispatch or historical trusted Core push/dispatch with the real Full validation, deployment upload and enforcement steps), with its original artifact digest; if no such campaign exists it fails explicitly. It never manufactures a clean-system verdict or starts the hardware job. It is not the NW-10 compact package.
Keep the artifact ID, separate receipt, revision and tree; check file hashes
before running. The delivery workflow cannot reach self-hosted jobs. Full film
handoffs use their existing immutable launcher/receipt. Follow
[the native-film instructions](../performance/native-film.md); a native physical
run is owner-operated on the intended adapter, with raw evidence retained
locally and sanitized evidence published. GPU experiment packages retain the
packaged verifier and hash-anchored launcher. **Physical Validation** is an
independent, opt-in trusted-main dispatch for provisioned Core/Canonical campaigns.
Existing local clean-system, audio, NW11, compact, and Work Graphs launchers
remain available offline. No new Ada/Blackwell run is required by this migration.

## Required-check migration and benchmarking

Before merging, compare **ci-verdict** with the old required checks in branch
protection/rulesets and the owner's pAIrallel repository configuration. The
2026-12-10 baseline API observation reports main as unprotected and an empty
repository ruleset list. This does not establish the external coordinator
configuration or remove any required process gate. The original administration
403 was an earlier observation, not the current repository setting.
Do not retire a required name in settings, bypass protection, or consider this
migration accepted until the owner has verified continuity. A newly added manual
workflow may not be dispatchable until GitHub registers it on the default branch.

The cadence amendment requires actual automatic PR Build and explicit PR
integration evidence before adoption. Verify the final current head/base/tested
merge/tree and run attempt, including the absence of a false green check from
unrelated labels. Observe the first actual postmerge current-main production
run and its three-resolution downloads; a premerge simulation cannot establish
that event or publication. Record unexecuted Windows or postmerge checks as
pending. Independent design approval is not final code approval or owner adoption.

Baseline: final R9 of PR #53, seven green workflows, 28 non-skipped jobs,
nine bootstrap calls (about 46.3 runner-minutes), total about 114.2 runner-minutes,
longest individual job about 29m32s in log timestamps. The comparable GitHub API timestamps include setup/post-job overhead: **115.53 runner-minutes, 29m45s wall clock, longest job 29m36s**, with the attempt-specific job/step inventory in `benchmarks/ci/r9-github-jobs.v1.json`. This last number is not the full PR elapsed time.
Use `tools/ci/benchmark.py --run run.json --jobs jobs.json` for observed candidates,
supply the complete attempt-specific API enumeration (all pages, unfiltered jobs), then record the exact tested merge SHA/tree, scope, cache state, selected native-lane
schedule, runner class and artifact counts alongside the API output. Export profiles
report nested CMake, DXC and WARP durations separately. A restricted run is not
a like-for-like comprehensive benchmark. Preserve equivalent proof coverage;
timing is a measured comparison, not a numeric acceptance gate for NW-18.

The native build lanes remain independent. The former two-lane full regression serialized Studio, geometry, compact, film and native delivery in one job (observed R4 36m48s by log timestamps). The authoring and film jobs consume the authenticated release template plus two generated shader headers from the release owner and configure their own local CMake root; no foreign CMake tree or object cache is transferred. Compact consumes the same early canonical A/B proof. Film consumes the existing independently rebuilt GPU probe or a single locally produced release-owner probe, plus the independent CPU oracle. All selected lanes return source-bound completion receipts and the final verdict still requires every selected gate. Full HD build and delivery no longer wait on the expensive 48x27 hosted WARP proof. Benchmark the resulting critical path and the added provisioning runner-minutes; no latency target is claimed without hosted results. GitHub Actions has job-end dependencies but no native step-completion dependency. Two small **hosted Linux** readiness jobs (`generated-ready`, `gpu-ready`; only if selected) wait for their own immutable uploads, not producer completion. They check current run/attempt, a successful SHA/tree/plan-bound producer step naming the artifact ID and content digest, and GitHub’s archive identity. Each Windows runtime then downloads by exact ID using the official download-artifact v4.3.0 SHA, verifies every file against its producer receipt, and only then executes. A failure before publication blocks that runtime; a later unrelated producer failure still fails the comprehensive verdict. No physical runner, external workflow dispatch, extra Windows install, or extra copy of the runtime payload is involved. Include the extra Linux readiness runner-minutes, upload-to-runtime scheduling overhead, and any cost/latency trade-off in the benchmark; this is not an unmeasured performance claim.

Native-only dispatches omit unrelated small-film CPU controls. When film and GPU scope overlap, the independently reproduced capability probe is transferred to the first film consumer rather than configuring a third same-contract build. A partial failed-jobs-only retry without an active exact-attempt producer fails immediately with `Re-run all jobs` instructions. Windows film provisioning now follows a successful CPU reference job. The film lane validates a direct, typed predecessor receipt bound to this run, the producer's actual attempt, and the independently checked plan/source/tree. It verifies GitHub's immutable artifact identity and hashes the ZIP before confined extraction; the existing payload and exact graph checks still apply. The transfer's ten-minute wall-clock budget includes metadata, redirects, reads, extraction and cleanup. Only explicit transient delivery errors may retry the same attested artifact ID within that budget. An earlier successful producer cannot qualify a failed-jobs-only retry. Other readiness roles and the final verdict are unchanged. Measure the CPU job's completion and queue effect separately from Windows setup; no run-time improvement is assumed.

Readiness checks use one conditional, ETag-aware attempt job-list request per polling cycle, jitter/backoff while producer state is unchanged, and one direct artifact-ID lookup after its successful marker rather than repeatedly listing archives. Transient network/server failures are retried within the original deadline; GitHub rate-limit reset and Retry-After are respected, while permission/identity errors fail closed. See [GitHub REST best practices](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).

The parallel-production control contract requires the tracked release-input helper and updated plan. Use a retained immutable artifact for a pre-split revision rather than executing an old planner against new job names.

## NW-18: measurement and earliest safe work

The pre-change source for NW-18 is main `35f051e9834ad62c67a01ba289131bb1e113bb6d`,
tree `016ee446c866d03a5a9f9fdec39fb2d1a5684650`. The [same-tree comprehensive PR
run](https://github.com/Bateriusz/nodewerk/actions/runs/46628524770), attempt 1,
took 22m08s including 31s before the first job and consumed 117.47 aggregate
runner-minutes. This is not a bill. It selected all seven registered productions
and the added reconstruction/Studio obligations. The reconstruction lane
linked both optional modes, exercised missing-runtime rejection and compared
song/cue identity, then captured Native on WARP. It did not exercise NVIDIA
inference or certify hardware. The historical [NW-14A R10
run](https://github.com/Bateriusz/nodewerk/actions/runs/46311449528) used
17m38s and 87.48 runner-minutes with less work. Do not treat the difference as
a slowdown for identical work. The exact [main push
run](https://github.com/Bateriusz/nodewerk/actions/runs/46632284896) is a separate
cohort: the trigger and tested SHA differ, and at least the PR-only diagnostic
step has different routing. Baseline records and scope are in
[`product-ci.v1.json`](../../benchmarks/ci/product-ci.v1.json).

- Keep the GPU waiter. In the pre-change PR sample, its Windows consumer
  started 22s after the last required marker and 685s before native proofs
  finished. Do not replace that overlap with a full producer barrier.
- The generated producer now configures the same clang-cl release preset in a
  fresh, separate runner-temp binary tree, after the GPU/capability marker and
  before the independent harness and BuildChecks. It builds, seals, uploads
  and checks its own exact generated receipt before announcing readiness.
  BuildChecks still uses its own independent build trees, after the generated
  upload, and must pass for the native-proofs receipt and final verdict. A
  post-upload producer failure may occur while the generated consumer is
  running, but it still fails the integration verdict. Retain the authenticated
  early waiter until the new marker/producer-end gap is measured for both
  comprehensive and core-only scopes; the old late marker cannot establish
  that a direct `needs` barrier is non-regressive. Supported pre-NW-18
  delivery revisions still use their own toolchain and proof code. The current
  workflow executes their proof commands directly if the exact checkout has
  no NW-18 profiler; it does not retry if a profiled command fails.
- The film job performs its pinned offline shader and standalone C++ contract
  checks before waiting for the probe and CPU receipts. All real WARP
  comparisons still require both verified inputs. This overlaps independent
  work with producer progress without removing checks or launching parallel
  WARP renderers.

For a qualified comparison, fetch the run record and **all** pages of the
**same attempt's** jobs from the GitHub REST API, then run:

```sh
python tools/ci/benchmark.py --run run.json --jobs attempt-jobs.json
```

Record the tested verdict SHA/tree, trigger, actual runner image/version from
job setup logs, cache restore state and selected scope, not just the runner
label or PR head. `readiness` measures successful marker completion to
Windows consumer start, separately from any archive download/verify and from
producer finish. A positive producer-end-minus-consumer-start means useful
producer/consumer overlap. Compare warm PR to warm PR and warm push to warm
push; record cold downloads and native-only/isolated-feature measurements
separately. Vary one optimization at a time where possible. Do not treat file
sizes, setup minutes or Linux wait minutes as billed usage or qualified savings.

Download `profile-windows-{production,authoring,film,native-proofs}` for the
same run/attempt. Inspect `version: 1` JSONL rows by logical scope and stage:
subprocesses have a parent span, and timings overlap their enclosing
operation. Do not sum parent and child as separate time. The bootstrap's
MSVC/SDK, CMake, Ninja, LLVM and DXC spans are separate from activation,
doctor, and cache-restore log times. Studio timings identify logical proof
calls, not verified pass/fail; the underlying report and job exits remain
authoritative. The Studio scope includes work done by its ordinary background
threads. Their subprocesses pass through without separate spans when no active
recorder context was inherited. The profile does not include paths, raw arguments, or
subprocess output. Missing diagnostic telemetry does not replace a failed
proof or qualify a run. Microsoft BuildTools and LLVM still require
installation on the observed warm-cache image; a verified portable download
hit does not imply a preinstalled toolchain.

Next, measure the actual authoring per-check costs and prototype bounded
parallelization of independent clean **build preparation**, not mutable
Studio work or WARP execution. The pre-change film proof spent 447.33s in
36 build/link commands versus 55.42s across 49 WARP readbacks. Native
production alone spent 548.05s in 56 links: seven targets, four genuinely
separate exports each, and a preliminary and final link per export. Keep the
preliminary PE import measurement and check the final PE against it; never
share binary/object state across independent exports. Before introducing
workers, isolate the first-use NW-02 C++ digest helper's shared temporary
build and cap both worker count and Ninja jobs. Report all proof and operation
counts, hashes/semantics, route-specific waits and remaining bottlenecks before
claiming an improvement over the measured reference.

### Historical bounded offline export trial (NW-18)

This section records the original trial, not the current defaults.
In particular, its explicit-delivery legacy policy does not apply to
current-source native artifact candidates governed by the NW-56
[native artifact export contract](../ci/design-contract.md#current-native-artifact-export).

The exact main push baseline qualified at 23m36s and 109.00 aggregate
runner-minutes. Its production lane was the critical path at 1393s,
including 804s for independent native exports. The same-tree PR's production
lane was shorter, and authoring was the last finisher. The different trigger,
queue and stage distributions make these distinct comparisons, not a measured
speedup.

Normal hosted CI provisionally opts into two production target workers when
at least two were selected. The default CLI and explicit delivery keep the legacy serial
path and CMake defaults; the explicit delivery also keeps passing the serial
value understood by historical source. An explicitly controlled one-target
plan runs with one worker. Only offline build/proof work runs in the pool.
Every controlled choice uses the same checked release template as a
read-only input and distinct target/arm CMake and DXC roots. Each
generated-player build receives the selected explicit CMake `--parallel`
cap; the provisional default is two Ninja jobs per build. No shader/PE/runtime object produced by
one arm is passed to another. The preliminary and final PE links and import
comparison are unchanged; fallback and the second DXR proof still build
independently. The private NW-02 helper is the real `nw_graph_cli` CMake
target, built with the verified release preset and absolute pinned Windows
tools. Its effective release/tool fingerprints and golden field digests
must match before any workers start. They use it read-only until they finish,
without consulting an ambient digest executable, compiler, cache or test
fallback. The selected roles are assembled and validated
in plan order only after all workers succeed. A failed/interrupted pool does
not assemble or upload any current production.

For a hosted serial/parallel pair, manually run **Continuous Integration**
twice against the **same reviewed ref/SHA**, once with input
`native_production_workers: '1'` and once with `'2'`. Use the direct
comprehensive CI workflow, not the separate Artifact Delivery workflow. The
validated choice controls only this native export step; both runs retain the
same exact-source plan, pinned helper and final verdict. Hold
`native_build_jobs` constant when varying native outer workers. Verify the
actual values in the `[NW18]` log and the workload in
`production.controlled-workers`. Hold both film controls fixed when
measuring production in isolation. Match runner image and cache state, and keep
the dispatch cohort separate from push/PR, `production.legacy-serial`, and
any pre-control source. The offline CLI defaults to the legacy path when
`NW18_NATIVE_PRODUCTION_WORKERS` is unset. Compare
per-target arm/phase counts (seven full-plan targets × four distinct exports
× two real links), source/package/manifest/PE hashes, every full-raster crop,
and final role inventories. Exclude only documented timing and timing-derived
seal fields when comparing the existing derived-target reports semantically;
each original receipt and archive must independently qualify. Report
production-stage/job wall time, total runner-minutes and peak memory/disk where
available. Two CMake builds cap Ninja scheduling, not internal LTCG threads;
retain the serial route if resource pressure erases the measured benefit.
There is no change to WARP, Studio, dependency pinning, or physical validation.

### Hosted film build-only trial

The instrumented R2 film proof took 468.22s (pull-request run
[46635813234, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/46635813234/attempts/1),
`windows-film` profile artifact
[15483316500](https://github.com/Bateriusz/nodewerk/actions/runs/46635813234/artifacts/15483316500)).
This is a stage observation from pre-control R2, not a matched result or
qualification for the final candidate. Its Common scene controls took
133.30s, including a 44.67s ambient C++ semantic-digest build and eight links;
the DXR controls took 92.09s, including eight links. Across the admitted
Common/DXR run there were 36 links (336.50s) and 49 WARP readbacks (43.99s).
The build and renderer are distinct costs.

Normal hosted film CI provisionally uses one outer worker with the same pinned private
NW-02 CMake helper and two Ninja jobs per build. The explicit two-worker trial
can overlap independent A/B exports or two of the scene-control exports
within one arm. It returns results in fixture
order and drains before running any WARP or CPU comparison for that group.
Every export keeps its own graph staging, CMake, DXC cache and output roots,
and both preliminary and final PE links. Only the canonical tooling binary is
shared read-only. Source/range/CPU/probe checks and the capability gate still
decide which DXR proofs are admitted; no optional build is queued otherwise.
Fallback, History, edit, unreachable dependency and fixed-tick proofs remain
independent and continue to run. No WARP invocation moves to a worker.

For a matched film comparison on the same reviewed ref/SHA, keep the direct
**Continuous Integration** workflow's `native_production_workers` unchanged
and select `film_build_workers: '1'` and then `'2'` in the same manual
dispatch cohort. Both choices use the same pinned helper and run the same
build-only batches before their serial proof work. Hold `film_build_jobs` at
the same explicit value (such as `2`) so only the number of workers on the
independent batches varies. Check the effective worker count
and cap in the `[NW18]` log. Keep scope, runner image/cache and queried adapter
capabilities comparable. Check `film.verify-shared-digest-helper` and the
batch scopes separately from readbacks. Compare real proof counts, fixed
ticks/crops, input/package/manifest/PE digests, controls and admission; no
need to expect identical timing metrics. Explicit delivery and standalone
CLI without the hosted variable retain the legacy serial path, interleaved
proof order and original CMake defaults outside this comparison. The film change
does not alter LLVM provisioning, Studio, or physical validation.

#### One matched comprehensive observation

R7's [one-worker run](https://github.com/Bateriusz/nodewerk/actions/runs/46651675478/attempts/1)
and [two-worker run](https://github.com/Bateriusz/nodewerk/actions/runs/46651681181/attempts/1)
both succeeded: same source `41402cb91ff309ff0fb88a5af071121d5eadcba6`,
tree `9252fa7b0e72bbe262c90a3443f60c25190afad0`, plan `51a31991…`,
seven native targets and 12 successful jobs. The film and production lanes
used the actual `windows-2025-vs2026` image `20261123.321.1` with four
verified warm portable-tool downloads in each lane. Both worker inputs
changed together; this is one paired observation, not repeated or isolated
single-lane evidence.

| Outer workers in both lanes | Run elapsed | Aggregate runner-min | Native proof | Film proof |
| --- | ---: | ---: | ---: | ---: |
| 1 | 30m19s | 117.82 | 1096.98s | 597.55s |
| 2 | 19m56s | 98.27 | 646.73s | 710.42s |

Elapsed and runner-minutes come from complete run/attempt job metadata;
native and film columns are their individual proof root spans, not sums of
overlapping subprocesses. Both proofs retained 56 native and 36 film PE
links, one helper link each, 272 native and 100 film DXC processes, and 49
serial film WARP readbacks. All 18 files in the separate CPU/offline film
bundles matched byte-for-byte. The three hosted WARP report files agreed on
capture hashes, comparisons and proof results; only startup timing, raw
smoke stdout/stderr hashes and the resulting bundle seal differed.
688 of 694 native files matched byte-for-byte, including all 29 EXEs, 21
packages, 560 crops, seven graph files and the link manifests. The six
differing native JSON files changed only in hosted export durations or
their derived hashes and seals.

Historical decision at this observation: keep two native workers and one film worker, both with two Ninja jobs per
build, as provisional defaults. Film's two-worker trial remains selectable.
The mixed defaults are not themselves measured by this pair. The two-worker R7 run, **19m56s wall and 98.27 aggregate
runner-minutes**, is the measured comprehensive reference for [NW-18](https://github.com/Bateriusz/nodewerk/issues/57).
The previous 15-minute and 70-runner-minute planning goals are retired, not
acceptance limits. Assess further changes against a comparable, exact
hosted run and verify equivalent coverage, receipts and artifact semantics.
The reference is neither a required cutoff nor evidence that a different
worker or provisioning policy has improved the workflow.

### Independent worker and build-job trials

Use `native_production_workers` with `native_build_jobs`, or
`film_build_workers` with `film_build_jobs`, in the ordinary direct
**Continuous Integration** manual run. The allowed combinations for
each lane are 1×1, 1×2, 1×4, 2×1 and 2×2 (outer workers × Ninja jobs per
build). Standard public Windows x64 runners have 4 vCPU and 16 GB RAM
([GitHub-hosted runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)).
The pilot caps nominal Ninja slots at four. The Linux plan rejects unsupported
pairs before any Windows job starts; valid pairs do not change the source or
coverage plan. Expanded 1×4 also requires
an observed four or more logical CPUs, at least 14 GiB physical RAM
and 8 GiB available at admission on that host; choose 1×2 or 2×1 if
this cannot be verified. Existing policies and legacy delivery are not
gated on these optional host observations. More than two outer workers
are not admitted yet: each independent PE build may start another
`link.exe` with its own LTCG threads and memory demand even at inner cap 1.
No LTCG flag, linker, helper or proof changes. The private helper still
builds once with two jobs; WARP still runs serially. Measure pressure
before proposing a three- or four-worker experiment on this runner.

Verify the `[NW18]` requested/effective values and the
`production.build-policy` or `film.build-policy` record in the existing
profile artifact. The record includes logical CPUs, physical RAM, RAM at
admission and sampled min available RAM/peak host CPU when reported.
Approximate one-second samples are system-level observations, not the
process tree's memory/cpu totals or hard LTCG limits. Compare those with
the actual build/link/DXC/WARP operation counts and root timings, not sums
of overlapping spans. A native request selecting only one target logs the
effective worker reduction without changing target admission or the cap.

Start with 1×2, 1×4, 2×1, 2×2 on each lane separately. Keep the other lane,
film toolchain and Studio policy fixed. Example for the native matrix; use
the same reviewed ref, then alternate or reverse the order for repeats:

```sh
# Examples only; run after the workflow and input choices are available.
for ratio in 1:2 1:4 2:1 2:2; do
  gh workflow run ci.yml --repo Bateriusz/nodewerk --ref "$REVIEWED_REF" \
    -f native_production_workers="${ratio%:*}" -f native_build_jobs="${ratio#*:}" \
    -f film_build_workers=1 -f film_build_jobs=2 \
    -f film_toolchain_setup=default -f studio_digest_helper=default
  # Let each run finish and capture its complete attempt/receipts before the next.
  read -r -p "Run captured; press Enter for the next trial. "
done
```

With native held at 2×2, compare film at 1×2 and 2×2 directly (then the
other allowed film pairs) to distinguish the provisional mixed defaults
from 2/2 without changing production. Keep tested source/tree, trigger,
runner image/build, warm-cache state and full workload comparable;
inspect both elapsed and aggregate runner-minutes. Record at least two
successful comparable warm observations per policy used to justify final
defaults. Record native-only/selected-scope ordinary PR results separately
with their exact scope, not as substitutes for comprehensive dispatches.
At the time of this historical trial, explicit/historical delivery and
physical or standalone tools retained their original uncapped serial
behavior; they were not controlled trial substitutes. This does not exempt
current-source candidate delivery from the adaptive execution policy. The 19m56s/98.27 reference remains an observation, not a
gate, and these matrix settings are not yet measured results.

### Opt-in Windows film toolchain provisioning trial

The instrumented R2 attempt recorded 45.80s in the film lane's LLVM setup.
That is an opportunity to measure, not a saved duration. The ordinary film
call path uses the MSVC `nw07-release` preset and its checked local copy of the
authenticated release template. Its shader tests invoke pinned DXC, its
standalone geometry/audio contract tests explicitly request `cl.exe`, and the
CMake shader packer receives the selected CMake C++ compiler. In the export
stage, the real pinned `nw_graph_cli` helper remains scoped across all graph
semantic digests; graph/song preparation and shader lowering before that
scope do not use an ambient helper. The admitted capability probe and WARP
readbacks execute their original jobs; the lean profile does not remove checks,
rendering or evidence.

Only direct **Continuous Integration** manual runs against the ordinary
exact source and plan can set `film_toolchain_setup: 'full'` and
`'msvc-only'`. Keep the explicitly supplied worker and build-job choices
for film and native production, reviewed source, image, warm/cold cache
state, attempt inventory and adapter/capabilities comparable. The default
`'default'`, pull requests, push, schedule, explicit Artifact Delivery,
historical source and other lanes retain their original full setup. Both
trials restore the same cache and neither publishes it, so a lean miss
cannot replace the full cache with partial downloads.

The two opted-in modes retain archive verification, exact selected MSVC,
linker, SDK, CMake, Ninja and DXC version checks, and the authenticated release
configuration fingerprint. Both also capture and recheck SHA-256 for the
activated executables, DXC DLLs and identified SDK headers/import libraries
actually selected via `INCLUDE` and `LIB`. These local before/after fingerprints
are not new upstream pins and do not claim to hash the entire SDK. Match the
installed layout: Microsoft's [shared DXGI header inventory](https://github.com/microsoft/win32metadata/blob/main/generation/WinSDK/RecompiledIdlHeaders/shared/dxgi1_6.h),
[Direct3D 12 SDK paths](https://learn.microsoft.com/en-us/windows/win32/direct3d12/directx-12-programming-environment-set-up)
and [UCRT SDK paths](https://learn.microsoft.com/en-us/cpp/porting/upgrade-your-code-to-the-universal-crt)
distinguish `shared`, `um` and `ucrt`. The
`profile-windows-film` diagnostic archive records the verified mode,
required tool hashes/versions, provisioning source, and current run, attempt
and exact source/tree in `film-toolchain-trial.json`. The two records must
agree on the required versions and hashes. The scoped doctor omits only the
LLVM alternative rows in the MSVC-only trial; this skips provisioning and
requiring LLVM without claiming the runner image has no preinstalled LLVM.
Compare `toolchain.bootstrap`, `toolchain.activate`, `toolchain.doctor`,
per-tool setup, full film proofs, stage/job/wall times and aggregate
runner-minutes. Do not mix in authoring's separate LLVM-dependent tooling,
delivery, physical validation, or weaker proof modes. A matched hosted
qualification is still needed before claiming savings.

### Opt-in Studio semantic helper trial

The instrumented R2 authoring lane spent 394.48s in the real Studio
integration. GUI/CLI export equivalence took 131.34s: its parent spent
50.94s building the ambient NW-02 helper and 42.22s in two visible player
links, and its real separate CLI took another 33.72s. A scoped helper only
in the parent would stop warming the old temporary binary for the CLI and
could move the 50.94s cost into the child rather than save it.

On a direct ordinary **Continuous Integration** manual run,
`studio_digest_helper: 'pinned'` tries one verified, private, same-run
NW-02 executable for the existing Win32 Studio integration and its **one**
independent CLI export. `'default'`, other events, historical or explicit
delivery, physical validation, and other authoring tasks keep their original
routes. Compare two runs of the same reviewed ref/SHA and worker/setup
selections. Keep the runner image, cache and scope comparable. The trial
uses the existing authenticated release-template signature, not feature
flags left behind in the shared build tree by other exports. The private
helper is not an output cache.

Only the original Studio export command is passed to the fixed internal
child bootstrap. The separate process still invokes the real tracked CLI
entrypoint with unchanged export arguments, working directory, output and
exit status; both exports retain their preliminary and final player links
and package/EXE byte comparison. The one transfer is bound to the current
parent, run/attempt, plan/revision/tree, authored graph, release-tool contract,
helper bytes and golden field vectors. Only the real hosted Tk worker
inherits the scope; already-started workers are cancelled/drained before
helper deletion, with no added WARP concurrency or change to runtime cache
or interactive Studio teardown. All original required software-adapter
checks and the final authoring receipt remain unchanged.

Inspect `studio.verify-shared-digest-helper`, `studio.pinned-cli-child`
and nested CLI timings together with the whole Studio step; compare actual
proof checks, output hashes, both links per export, and total job/runner-minutes.
No improvement is established by removing a compiler line from one span
or by an offline fixture.
