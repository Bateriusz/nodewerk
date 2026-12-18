# Product CI routing

Before changing workflows or routing, read the [CI design contract](ci/design-contract.md)
and complete the [CI preflight checklist](ci/preflight.md).
The [workflow separation](ci/workflow-separation.md) specifies execution cadence,
source authority, evidence transfers and adoption. [ADR 0011](architecture/0011-product-ci.md)
retains the integration and historical delivery contracts.

| Purpose | Trigger | Evidence and scope |
| --- | --- | --- |
| PR Build | PR open, reopen or synchronize against main | One cached Windows owner; shared Release compiler/player root, independent Debug Studio after its required generated headers, Python syntax/entry checks. Adaptive build/link allocation. `pr-build` establishes buildability. |
| PR Focused Tests | Manual dispatch on the exact current source branch of an open same-repository PR | Requested existing pytest paths/node IDs on Linux or Windows. Linux uses CPU-sized workers; reviewed isolated Windows selections (including exact subsets of the existing independent Python harness shards) use audited workers; CPU-only/harness workloads skip native provisioning, and unknown or changed inputs retain the authenticated serial route. Parameters are data; results identify selection and source. No bespoke per-PR workflow enters main. |
| Integration (`ci.yml`) | Explicit PR `ready_for_review`; manual and weekly regression remain available | Existing source-bound plan, complete portable inventory, selected independent native/runtime checks and `ci-verdict`. Only the PR-associated exact tested merge qualifies that PR. |
| Diagnostic Artifacts | Manual exact-source dispatch | Compiler/player/Studio diagnostics, selected fixtures, configuration and hashes; no production or physical qualification. |
| Qualification Artifacts | Manual exact-source/profile dispatch | Selected independent build and verifier routes for qualification material. A new candidate dispatch has its own identity and is not required integration. |
| RTX Artifacts | Manual exact-source/profile dispatch | Selected immutable hardware bundles with their own receipts. Creating a bundle does not run hardware or close a physical gate. |
| Production Demos | Main update after integration; manual exact open PR branch | Main: complete catalog and FHD/QHD/UHD. Manual: only selected registered demos/extents; separate premerge role. Shared independent offline verification; main-only independent Studio build/verify chain with immutable Actions artifact; no external publication or hardware claim. |
| Physical Validation | Existing explicit trusted-main opt-in | Claim-specific actual physical evidence under the physical validation playbook. |

The explicit RTX Artifacts `film-local` PR profile builds the four selected FHD
candidate films on the authenticated open PR head containing current main.
It does not require or publish a Production Demos run. Independent offline
receiving and the applicable physical acceptance gate precede merge; main
Production Demos remains the separate postmerge shipping authority. See
[the local handoff contract](film-local.md).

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
is requested; it does not turn every edit into a full run. Reusable engine and independently verified artifact integrity gates remain in
integration. Demo-specific hosted fidelity gates retire under the owner policy,
without requiring an equivalent hosted rendering substitute.
Ordinary current-source integration uses `hosted_render_policy=bounded-v1`:
256x144 native ray/particle controls and existing small history/media witnesses
using the nonshipping no-LTO nw07-ci-fast template,
320x180 neutral Studio previews, and offline closed-section checks. Full QHD/FHD
readbacks and repeated historical film qualification are not mandatory; explicit
and historical delivery retain their original scope. See the hosted raster
budget in the CI design contract. Production profiles remain unchanged.
Current portable integration authenticates the complete collection, separates
explicit reviewed on-demand demo nodes, and divides its exact mandatory engine
complement among audited CPU-sized shards. The partition binds both inventories
and reasons, and requires one exact-source, same-attempt aggregate. The
[portable pytest contract](ci/design-contract.md#portable-pytest-capacity-and-qualification)
owns the capacity, evidence and historical compatibility rules.
The shared portable payload cache is never a build result.
See the current [impact map](../ci/impact-map.v1.json), [test ownership](../ci/test-ownership.v1.json)
and [reviewed node inventory](../ci/required-portable-nodes.txt) for executable details.

## Unified adaptive CI candidate (#222)

This section describes the unified adaptive target routing, subject to the
engineering process adoption rule. The architecture combines portable/native
improvements and adds
independent compact, Work Graphs and balanced release-sample owners when
the plan has independent responsibilities. The native-production split is
retained only for explicitly selected historical delivery. Single-group or
historical delivery retains the original compatible route. Release-sample
shards share the exact plan; the final verifier reassembles the complete
inventory and runs the existing full independent verification.

Current-source integration does not select full or short start004, channels15,
Theta, Debris, Bunt or Stairwell production-scene observations. The previous
mandatory start004 qualification label is not a gate. Experimental start004
qualification profiles and the budget-comparison matrix are outside this
candidate; their exact implementations remain in the original draft PRs
and prior #222 history. The explicit qualification/redelivery and generic diagnostic tools remain
available. Current-source candidates use current adaptive scheduling;
older-source compatibility and immutable redelivery retain their original
contracts. Generic NW-04/NW-09 runtime
contracts remain selected independently. The current core raster owner also runs
four neutral 64x48 filter captures (off, A→B hot, B cold), with an independent
scalar oracle, stale-A rejection and exact-source/run/attempt evidence. It does
not execute the authored Bunt scenes or claim their full qualification.
On affected retained geometry inputs and comprehensive runs, the same raster
owner executes the neutral 48×27 literal and recipe pair using that observed
reader and its existing NW-02 helper. The two WARP sessions run serially and
capture four ticks each under the 300-second pair deadline. The final verdict
authenticates the immutable attempt payload and independently replays the
source, package, raw INIT, frame, and retirement checks. Loft selection is
independent. The full Debris views remain on the explicit historical route.
Affected retained two-group changes use the same observed reader in a
separate serial six-frame 96×96 proof. It checks ordinary seek/re-entry, hot
reload with all 37 INIT dispatches, cold equivalence and each of the 156
delivered Windows shader slots. The final verifier reopens the source, typed
packages and the immutable attempt evidence independently. The larger
source-derived pair is available through the exact Windows PR Focused Tests
selector and carries its own sealed evidence. Its private setup is bounded
separately from the 340-second comparison and 20-second cleanup/seal envelope.
Release samples produce and verify
neutral fixture archives; public authored samples and Bunt/Theta native-image
companion archives are not required in the ordinary current hosted plan. Historical exact-source redelivery keeps its
original receipt and validation rules.

The current NW-11 `gpu-runtime` job retains both independent native builds
and verified canonical/specialized PE/NWP/DXIL binding, four Common/fallback
command smokes and the existing capability/negative contracts. Its two
specialized execution outputs are `NOT_RUN/PHYSICAL_REQUIRED`; the
source-bound `physical-required-v1` plan and final verdict require both.
The old FHD Mesh/Ray WARP loop is historical-source compatibility only.
For current GPU + canonical plans, the independent NW-07 diagnostic sibling
runs on the already selected residual Windows proof host, not on the
canonical upload host or an extra runner. The GPU handoff requires both real
receipts; its source qualification still requires every selected owner.
Both current `gpu` artifact bundles remain independently built and
verified for physical RTX; no hardware acceptance is inferred from delivery.

The split compact owner starts its independent local build before the two
authenticated artifact waits; canonical-dependent operations remain after
verification. The authoring owner builds independent generic/frozen package
fixtures and the NW-17 reconstruction host before waiting for release inputs;
actual exports, source verification and native/WARP checks remain after the
authenticated install. The four retained wire families and the neutral recipe
reader controls execute independently on one dynamically placed Linux shard,
sharing one fresh immutable reader.
Exact Debris master qualification is explicit; neutral mixed-bank/source replay
and negative engine checks remain mandatory. Current ordinary NW-01 clean A/B pairs and bounded Section
Loft package compilation partition the detected CPU slots; reports,
comparisons and actual native readbacks remain ordered and serial.
If both neutral spatial and bounded loft are selected, the latter uses
the already observed Clang Debug Common reader via an authenticated
same-attempt immutable payload. The final verifier binds the reader bytes
to the loft evidence. Narrow loft and historical Release qualification
retain the local reader build; no build-tree or independent-arm sharing.

Ordinary native and film export, PR Build, production and direct CI CMake
builds use the runner's detected budget; memory may reduce concurrent native
build slots. The current native-proofs owner schedules six scoped NW-01
fixture arms, independent NW-11 builds and isolated runtime-input builds
without adding runner jobs. Generic/frozen package fixtures run independently;
the whole-film single-target linker uses its measured child allocation.
Runtime input workers share one verified NW-02 digest helper. The two
independent Windows harness jobs use audited allocated-N pytest. The focused
dispatcher admits reviewed isolated CPU/native/harness selections via the
committed PR registry. CPU-only/harness modes skip native provisioning.
Unclassified, changed-input stock classes and cross-class Windows focused
workloads retain their conservative serial route; genuinely new/revised
selected declarations can qualify their exact selections with the same
dispatch inputs. An unrelated registry edit does not exempt an affected
unchanged class. Independent
internal phases should still use the available budget safely. Shared native
state and contentious WARP remain serial. Nested pytest children have one
build slot. Manual
comprehensive dispatch defaults to paired auto; numeric pairs are explicit
benchmarks. The shared hosted Windows action activates the pinned MSVC
environment once before disjoint CMake, Ninja, LLVM and DXC provisioning
processes, throttled by the detected CPU allocation. The composite
bounds the bootstrap and its nested Jobs, and a single first-fault
family bounds each provisioner (including acquisition, extraction and
receipt). Every started child must retire before successful promotion;
failed scratch is quarantined. Only the parent
publishes the combined tool provenance/PATH; every archive/version check
and final independent activation/doctor remains mandatory. Version
resolution and doctor reuse the banner just observed from the exact
executable instead of executing the same probe twice. Local and direct
historical bootstrap retain the serial default.

Use the non-gating attempt report and explicit numeric pairs in an
ordinary authorized CI dispatch for comparable measurements. No permanent
benchmark matrix, per-task workflow or duplicated diagnostic lane is admitted.
New owners must have a distinct claim, an audited nonduplicate workload,
true dependencies, an appropriate phase/job budget and live console timing.
No measurement automatically changes policy. Current exact-source artifact
candidates (including RTX film-native) whose plan selects native production
use the [bounded native export route](ci/design-contract.md#current-native-artifact-export)
instead of historical serial delivery. This is separate from Production
Demos shipping, but shares its allocator and process containment primitives.
Independent native arms and per-target CPU reference can overlap within one
shared pool. Current RTX film-native retains reference crops; build-only
does not generate them. Keep the same artifact and reference predicates;
historic source delivery remains compatible.

The non-gating `ci-performance` owner records actual elapsed time through
the final verdict, initial queue, aggregate runner-minutes, last upstream
completion and the longest jobs/stages for the same attempt. It cannot
turn a failed proof green. Review actual hosted evidence before claiming
a latency improvement.


### Native engine-only integration

Current-source ordinary integration excludes registered native production
exports, historical production inspection and CPU image regeneration.
Windows film uses one neutral native UHD package/PE with the CPU-only
decoder, independent Linux reassembly and bounded self-contained pixel
oracles. NW-17 and NW-09 use neutral fixtures. The existing whole-film owner retains
the offline closed-section edit/reopen/restore contract and six 96x54 neutral
precision captures, with a central FHD-ray crop, independent reference and
attempt-bound source/pixel verifier; the old FHD proof remains explicit.
Authored reconstruction and
Asteroid Tunnel showcase verification remain explicit. The release-template
producer publishes the pinned graph digest CLI together with immutable inputs;
consumers authenticate it, verify local tool identity and run golden vectors
without recompiling it per Python process. Independent production shipping
and clean-build reproducibility contracts are unchanged.

### On-demand portable demo checks

The explicit [demo-validation inventory](../ci/demo-validation.v1.json) is
not a skip allowance. Current hosted portable preparation collects all nodes,
requires their functional owners and both reviewed inventories, excludes only
the recorded demo selectors, and independently recomputes the exact mandatory
complement in the workers and verifier. Unlisted new tests are mandatory. The
same original test code is retained, with the mixed Windows spatial and
real-DXC Candytron tests split at the neutral/actual-source boundary.

Run the on-demand tests locally with `python -m pytest <exact-node-or-file>`,
or use PR Focused Tests for an existing `tests/...` selector. Inspect the
reviewed selectors with `python tools/ci/demo_validation.py`. Optional tests
under `samples/` retain local/project execution. The Cube original Node.js
reference tests (`node --test tools/nw20/*.test.mjs`) are explicit validation
only. Main Production Demos continues independent complete shipping validation.

### Shipping targets versus engine fixtures

For the ordinary current-source plan (explicit PR integration, schedule and
direct comprehensive dispatch), native targets under `fixtures/` and
neutral release fixtures remain engine checks. Registered authored
production targets, the complete Cube player, public editable samples and
the copied actual Bunt fixture do not enter the ordinary integration build.
Source enrollment, Git closure and continuity still fail closed before
selection. Main Production Demos independently enumerates the unfiltered
shipping catalog and verifies every complete FHD/QHD/UHD artifact.

Automatic Production is latest-main-only: concurrency is source-scoped, so a
stale rerun cannot replace a queued or active newer source. Only after
freshness and merged-PR admission does the isolated retirement owner cancel
older production push run numbers. Manual candidate runs have a separate
namespace and read-only job authority; freshness is checked for the exact
open PR at every existing boundary. Candidate selection and rollout are
specified in [NW-57 delivery](ci/nw57-delivery.md). Native distribution uses one pinned release
template and one admitted NW-02 helper per producer. Its twelve distinct
profile/variant export owners run with CPU/RAM-limited child allocations,
at most two heavy native owners on the same runner, using the common
bounded process-tree scheduler. Never share a mutable export cache or
generated CMake build directory across owners; independent Common/Fallback
and DXR/DXR-B reproduction remain required. Whole-film export retains its
single reusable mutable link tree, so FHD/QHD/UHD links are serialized.
Preparation of the next extent runs concurrently with the previous link:
one ordered same-attempt shader-cache writer, one shared-tree writer, and
sealed profile assets bound to source, plan, run and attempt. The common
scheduler splits CPU/RAM between these independent stages; shader workers
and LTCG links respect their child slots. The actual native package check
and independent Linux reassembly remain required, and CMake emits live output.
Linux reopens the three profiles in separate processes, sized by detected
CPU allocation and available RAM (including visible cgroup memory limits).
The verifier checks the same sealed receipt and source independently and
retains all native reconstruction and shader replay predicates. One private
source-derived NW-02 CLI is copied and golden-checked per verifier; the
same-attempt official DXC archive may be acquired once under a file lock
and is hash-checked on every read. No compiled replay output is shared
between profiles. All verifier subprocesses inherit the private owned
Linux process group (including replay tools), with a shared absolute
phase window, per-command caps and fault-relative retirement. Charge
the unchanged aggregate 900-second sampled replay allowance from live
per-profile clocks, including concurrent active work; a failed or
over-budget arm cancels queued profiles and retires all active groups
before releasing scratch.
Failed or unconfirmed children cannot promote a receipt or release
possibly still-owned scratch. The independent Linux verifier and full
three-resolution catalog remain authoritative; no physical claims or
fixed runtime performance threshold are introduced. Compare actual
hosted producer/verifier stage timings before claiming a speedup.
No physical claim is inferred. Explicit legacy delivery profiles and the
existing exact authenticated historical NW-23 comparison retain their
original named contract. Reproduction investigations remain opt-in.

Portable engine shards and the Windows Python harness use role-parameterized reusable workflows. Windows split owners share exact YAML command bodies where identical; role guards and evidence-producing step names remain separate. Do not copy command bodies into another owner. Current-source manual diagnostics use the same measured owned-build scheduler as PR Build; release headers remain the only shared build barrier, while Release, Studio and diagnostic trees receive disjoint CPU/RAM budgets.

For all new validation (including Standard tasks), apply the
[controlling CI design rule](ci/design-contract.md#ci-design-and-change-admission)
and inspect the [focused-test reference](ci/design-contract.md#focused-test-reference-and-qualification-status).
The shared focused dispatcher remains neutral; the
[disposable lifecycle](ci/design-contract.md#disposable-focused-test-lifecycle-nw-56)
owns clean-template onboarding, temporary paths, intentional shared CI
changes, evidence and cleanup through ordinary review. Focused receipts are
not integration approval. Evaluate actual hosted critical paths
without fixed runtime targets; the NW-56 candidate's additional isolation
and production paths require their own qualification.
