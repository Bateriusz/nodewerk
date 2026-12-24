# Nodewerk — a public pAIrallel showcase project

**Nodewerk is a public showcase repository for [pAIrallel](https://github.com/Bateriusz/pAIrallel).** Its purpose is not only to build a demoscene engine, but also to demonstrate how a non-trivial software project can be designed, decomposed, implemented, reviewed, verified, and evolved by the pAIrallel workflow.

pAIrallel is an AI software-development orchestration system. It defines and coordinates a team of specialized **architects**, a **lead architect**, **implementation agents/programmers**, and independent **reviewers**, assigning different models and roles to planning, implementation, verification, revision, and final review instead of relying on a single agent to perform the whole development process. The system also supports and verifies implementation results through automated tests run locally or through CI, so code review and acceptance can be tied to reproducible build, test, hardware-evidence, and regression results rather than to source inspection alone.

Nodewerk was designed end-to-end by the architects working through pAIrallel. The initial project brief was supplied as a single architecture task; the architects turned that brief into a concrete technical design, and the lead architect decomposed the resulting architecture into the ordered implementation roadmap **NW-01 through NW-12**, with explicit dependencies, acceptance criteria, measurement requirements, and subsystem boundaries.

The starting task asked the architects to design a modern, size-conscious, operator-graph-based demoscene engine inspired by the ideas behind Farbrausch's Werkkzeug tools and the public `fr_public` codebase, but redesigned for contemporary Windows systems and NVIDIA GeForce RTX 40-series and RTX 50-series GPUs rather than porting the historical implementation. From that brief, the lead architect chose a Windows 11 x64 / Direct3D 12 / C++20 architecture split into **`nodewerk-studio`**, the **`nodewerkc` whole-demo compiler**, and a highly specialized **`nodewerk-player`**. The NW-01…NW-12 roadmap then builds the system progressively: establish the toolchain and measurable hardware/runtime baseline; define versioned typed operator DAGs and deterministic evaluation; create offline shader lowering and the compact `.nwp` package contract; implement the minimal D3D12 player; specialize whole graphs and resource schedules; add procedural textures, meshes, scenes, animation, and the integer timeline; deliver and benchmark a complete 256 KiB-class architectural proof; add the interactive authoring editor and incremental GPU caching; introduce explicit temporal state for particles and feedback; investigate true 64 KiB-class exports; evaluate advanced RTX features only where measurements justify their cost; and finally add optional deterministic procedural audio. The intended end result is a modern operator-based demoscene production system in which a rich authoring graph can be compiled, specialized, stripped of unused functionality, and exported as a very small standalone GPU-driven demo for current RTX hardware.

The original NW-01…NW-12 decomposition also became part of the showcase experiment itself. The lead architect initially expressed some hardware acceptance requirements too narrowly, binding validation to an exact RTX 4060 SKU even though the architectural intent was capability- and generation-based RTX 40-series/Ada support. Because the project had physical access to an RTX 4060 Ti and an RTX 5070 Ti rather than that exact SKU, the backlog required a planning-level correction. This resulted in **NW-01A**, which introduced a durable capability-based GPU support policy and realigned the downstream NW-02…NW-12 requirements while preserving explicit performance-reference contracts where an exact device really matters. The physical NW-01 validation also exposed how much of the Windows toolchain setup, Full/CleanSystem verification, hardware evidence capture, artifact provenance, and staging process still depended on handwritten operator steps. That experience led to **NW-01B**, which turned the validation workflow into repository-owned PowerShell tooling, made the process reproducible and fail-closed, and required local execution and GitHub Actions to share the same provisioning and verification logic. As a result, the scripts created to automate the physical validation workflow became part of the project's CI path as well, reducing drift between local hardware qualification and automated CI verification.

## Architecture Overview (Three-Product Split)

1. **`nodewerk-studio` (Authoring Application):** Interactive operator-graph editor and profiling host.
2. **`nodewerkc` (Whole-Demo Compiler):** Compiles a versioned typed operator graph through backend-neutral optimized expressions and scheduled GPU passes into a compact demo package and generated player link manifest, compiling shaders offline via HLSL/DXC (Shader Model 6.0).
3. **`nodewerk-player` (Specialized Standalone Player):** Exception-free, RTTI-free Windows 11 x64 Direct3D 12 standalone player linked against the generated player link manifest with platform security mitigations retained.

See [`docs/README.md`](docs/README.md) for the full NW-01 Architecture Decision Records, dependency inventory, capability and toolchain manifests, size ledgers, and verification entry points.

A complete Studio film and its procedural score can be [exported to one standalone Windows EXE](docs/whole-film-export.md) with the standard `nodewerkc export` command.

## NW-03 Compiler-to-Player Contract

`nodewerkc` validates a typed graph, lowers reachable `ShaderExpr` DAGs to fused
specialized HLSL, compiles offline with pinned DXC (`1.8.2407`), validates and
strips DXIL, and atomically publishes a reproducible `.nwp` v1 package. Source
maps, reflection tables, compiler/profile fingerprints, and the original graph
remain development sidecars/build reports.

```bash
python tools/nodewerkc.py validate fixtures/nw03/math_noise.nwgraph
python tools/nodewerkc.py compile-package fixtures/nw03/math_noise.nwgraph build/math_noise.nwp \
    --report build/math_noise-report.json --dev-sidecar build/math_noise.dev.json
python tools/nodewerkc.py inspect build/math_noise.nwp
python tools/verify_nw03.py --mode Full --summary-json build/nw03-verify.json
```

See [`docs/nw03-compiler-player-contract.md`](docs/nw03-compiler-player-contract.md)
and [`docs/nwp-format-v1.md`](docs/nwp-format-v1.md). `verify_nw03.py --mode Full`
requires real pinned-DXC compilation and sanitizer-backed parser fuzzing and
returns nonzero if any required check is unavailable.

## Verification Entry Point (`NW-01`)

- **Cross-platform schema, dependency closure, reproducibility, and fixture contract suite:**
  ```bash
  pytest -v
  ```
- **Windows 11 x64 PowerShell verification runner (`Full` and `CleanSystem` modes):**
  ```powershell
  pwsh ./tools/verify-nw01.ps1 -Mode Full
  pwsh ./tools/verify-nw01.ps1 -Mode CleanSystem
  ```
- **GPU-less CI concrete build gate (no physical-evidence claim):**
  ```powershell
  python tools/verify_nw01.py --mode BuildChecks --summary-json build-checks.json
  ```

`Full` records two-clean-directory reproducibility results, validated offline DXC DXIL
evidence, measured size ledgers, and D3D12-validation fixture runs. `CleanSystem` records
SDK-absence checks and the observed GPU compute readback hash on the target machine.

`Full` exits `0` only when the complete baseline and physical evidence are verified, `2` when
concrete checks pass but RTX 4060 Ti/RTX 50-series or clean-system evidence remains unavailable,
`3` when required build/toolchain coverage (including MSVC/LTCG and failure-recovery
diagnostics) was skipped or unavailable, and `1` when a build, schema, dependency,
reproducibility, or fixture-validation check fails. Physical evidence is accepted only when
its recorded executable hashes and toolchain provenance match the selected, verified release
ledgers. `BuildChecks` performs the concrete build/reproducibility/dependency/failure-recovery
checks without claiming physical coverage; it exits non-zero if any required build check was
skipped.
Measured benchmark capture (timing, committed memory, capabilities) is available through
`python tools/verify_nw01.py --record-benchmark <tier> --binary-dir <deployment-dir>`.

## NW-04 Package Player

`src/player/package_player.*` consumes the finalized NW-03 `.nwp` v1 package without
redefining its capability identity. It validates exact emitted requirements against
live D3D12 queries before bulk allocation, queries adapter-specific resource sizes
and alignments, executes package initialization instructions once, and executes
ordered frame instructions at supplied ticks. The package-only compute and
fullscreen-display fixture is `nw_package_player_fixture`.

```bash
python tools/verify_nw04.py --mode ContractsOnly
python tools/nw04_fixture.py --output fixtures/nw04/compute_display.nwp
```

`Full` and `Hardware` qualification require a real offline-compiled NW-03 package
and the native Windows player. Missing Ada or Blackwell execution coverage remains
`pending_unverified`; the synthetic contract fixture is never accepted as hardware
evidence. See [`docs/nw04-player-runtime.md`](docs/nw04-player-runtime.md).

## NW-05 Typed-Graph Export

`tools/nw05_optimizer.py` performs whole-graph typed lowering with constant
propagation, dead-node/dead-output elimination, common-subexpression
elimination, bounded correctness-checked fusion, initialization/frame
partitioning, and field-specific reversible quantization.
`tools/nw05_schedule.py` emits explicit single-queue logical schedules and proves
adapter-specific alias groups at startup without serializing portable physical
offsets. `tools/nw05_export.py` publishes one artifact per capability profile,
with the common profile kept free of optional code, shaders, dependencies, and
budget accounting.

```bash
python tools/nodewerkc.py export fixtures/nw05/procedural_image.nwgraph build/demo \
    --dxc <pinned-dxc> --player-template <specialized-player.exe> \
    --report build/demo-report.json
python tools/nodewerkc.py inspect-size build/demo
python tools/verify_nw05.py --mode ContractsOnly --summary-json build/nw05.json
```

The exported graph is the sole source of the procedural demo content. The
generated executable embeds the unchanged `.nwp` v1 package and drives the
existing `PackagePlayer`; there is no hand-edited package or per-demo player
logic. Windows native and Ada/Blackwell alias/output-equality checks remain
`pending` until executed through the NW-01B evidence harness. See
[`docs/nw05-typed-graph-export.md`](docs/nw05-typed-graph-export.md).

## NW-06 Procedural Scene & Integer Timeline

The NW-06 proof exports a seeded 256x256 Noise2D material, a 64x32 parametric
torus, and 256 procedurally placed instances through the existing typed-graph,
NW-05 export, and `.nwp` v1 PackagePlayer path. GPU initialization generates the
texture, vertex/index buffers, dense instance/material tables, and one indirect
argument record; the frame schedule contains exactly one conventional indexed
instanced indirect draw, analytic lighting/twist deformation, an absolute-tick
camera curve, half-resolution bloom, and tonemapping.

```bash
python tools/nodewerkc.py export fixtures/nw06/procedural_scene.nwgraph build/nw06 \
    --dxc <pinned-dxc> --player-template <specialized-player.exe>
python tools/verify_nw06.py --mode ContractsOnly --summary-json build/nw06.json
```

Timeline time is 48,000 integer ticks per second with checked monotonic-clock
conversion and rational capture steps. Curves record bounded quantization error
and retain a full-precision escape hatch; event delivery uses ordered IDs over
`(previousTick, currentTick]` with explicit seek/replay resets. Ada/Blackwell
fixed-tick evidence remains `pending_unverified` until the identical common
artifact is executed on both representative hardware tiers. See
[`docs/nw06-procedural-scene.md`](docs/nw06-procedural-scene.md).

## NW-07 256 KiB Architectural Proof

NW-07 freezes the NW-06 scene as a canonical **20-second looping 1920x1080**
production with 256 seeded torus instances, generated noise material, an
animated absolute-tick camera and twist, analytic lighting, half-resolution
bloom, and ACES tonemapping. The exporter consumes only the frozen graph and
pinned build inputs through the existing compiler/package/export/specialized
player path and publishes one self-contained Windows x64 executable that embeds
the `.nwp` package and offline-compiled shaders.

```bash
python tools/nw07_export.py --output build/nw07 \
    --player-template <specialized-player.exe> --dxc <pinned-dxc> \
    --report build/nw07-export.json
# Reproducibility export report (usable as Full's --build-report):
python tools/nw07_export.py --output build/nw07 \
    --player-template <specialized-player.exe> --dxc <pinned-dxc> \
    --reproducibility-root build/nw07-repro \
    --report build/nw07-reproducibility.json
python tools/verify_nw07.py --mode ContractsOnly --summary-json build/nw07.json
python tools/verify_nw07.py --mode BuildChecks \
    --player-template <specialized-player.exe> --dxc <pinned-dxc> \
    --summary-json build/nw07-build-checks.json
python tools/verify_nw07.py --mode Full \
    --fixture <player.exe> --package <export-dir> \
    --evidence benchmarks/nw07/hardware-evidence.json \
    --build-report build/nw07-build-checks.json
```

The hard gates are a **262,144-byte** complete runnable distribution
(131,072 bytes is a reported stretch measurement only), process-start-to-first-
present within **2 seconds**, peak engine-committed GPU resources at most
**512 MiB**, and per-run p99 GPU frame time and CPU submission time each
strictly **below 16.67 ms** in three uncapped 60-second runs after a five-second
warm-up under `nw07_perf_ref_v1`. The performance contract freezes the exact
RTX 4060 Ti reference board, host, environment, toolchain, artifact, quality,
cache, tools, metric definitions, percentile method, and protocol before
certification.

Correctness coverage (representative desktop Ada and Blackwell) is separate
from performance certification and binds to the identical final artifact.
`benchmarks/nw07/hardware-evidence.json` remains `pending_unverified` until the
physical captures and matching reference-host runs are recorded. The 128 KiB
stretch value, process RAM, driver memory, startup pipeline time, generation
time, image-quality metrics, 1440p scaling, and diagnostic sibling-build
overhead are reported without becoming new absolute gates. See
[`docs/nw07-256k-architectural-proof.md`](docs/nw07-256k-architectural-proof.md).

## NW-08 Authoring Editor (`nodewerk-studio`)

**[Nodewerk Studio downloads (Windows x64)](https://github.com/Bateriusz/nodewerk/actions/workflows/production.yml):** open a Production Demos run on main with a successful `studio-verify` job. Download the `nodewerk-studio-win-x64-…` artifact (14-day retention), extract the Actions archive and then the inner Studio ZIP, and launch `Launch Nodewerk Studio.cmd`. The package includes its runtime; standalone EXE generation still requires the documented developer checkout and toolchain. The build-input artifact is not the final download. See [NW-57 delivery and rollout](docs/ci/nw57-delivery.md).

NW-08 adds the separate, minimal `nodewerk-studio` authoring application. It
creates the frozen NW-07 proof graph in memory, edits graph connections,
parameters, and curve keyframes, scrubs the integer timeline, previews through
the existing package-player runtime, and exports through the unchanged
`nw05_export.export_graph` / `.nwp` v1 path used by `nodewerkc`.

```bash
python tools/nw08_studio.py gui --player-executable <diagnostic-player.exe>
python tools/nw08_studio.py report --preview --tick 240000
python tools/nw08_studio.py export build/nw08-export \
    --dxc <pinned-dxc> --player-template <specialized-player.exe>
python tools/verify_nw08.py --mode ContractsOnly --summary-json build/nw08.json
```

Editor layout, selection, undo/redo, timeline position, and GPU-cache budget are
authoring-only state and never enter canonical graph identity or release output.
Asynchronous preview jobs are gated by both immutable graph snapshot generations
and a D3D12 device-instance recreation epoch. GPU realizations are keyed by full
semantic/compiler identity plus capability-profile ID/digest, driver/OS/toolchain
identity, and actual adapter/device identity; RTX marketing names never define
a cache predicate, compiler target, or device epoch. Real hardware preview,
GUI/CLI export equivalence, and device recreation remain
`pending_unverified` until executed on a Windows host. See
[`docs/nw08-studio-authoring-editor.md`](docs/nw08-studio-authoring-editor.md).

## NW-09 Explicit Temporal State

NW-09 extends the existing typed DAG and compiler/package/player path with
explicit temporal state for particles and feedback. A History declaration
declares its state type, initial value, reset policy, and fixed 120 Hz step
rate. At 48,000 integer timeline ticks/second every simulation tick is exactly
**400 ticks**. Previous-tick state is an external scheduler input, writes commit
only when a tick completes, ordinary cycles remain invalid, and temporal state
is never treated as a pure cached output.

History-free exports keep the unchanged `.nwp` v1.0 bytes and link no History
or checkpoint support. Stateful documents use the explicit `.nwp` v1.1
extension with optional `HIST`/`CKPT` sections. Current/previous state resources
are distinct ping-pong resources with fence-safe lifetime and memory-budget
accounting. Checkpoints are compatible only when version, tick, semantic/
state-layout hash, and capability-profile ID/digest match; device checkpoints
additionally bind to the actual D3D12 device lifetime and NW-08 recreation
epoch. Packaged checkpoints report their byte cost and make no portable GPU
state claim.

```bash
pytest -v tests/test_nw09_history_graph.py tests/test_nw09_temporal_runtime.py \
    tests/test_nw09_export_and_package.py tests/test_nw09_preview_and_safety.py
```

See [`docs/nw09-temporal-state.md`](docs/nw09-temporal-state.md) and
[ADR-0008](docs/architecture/0008-nw09-temporal-state.md). Windows D3D12
execution/synchronization on representative Ada and Blackwell hardware remains
separate physical evidence and `pending_unverified` until captured.

### CI, playable artifacts and physical handoffs

[Product CI and artifact delivery](docs/architecture/0011-product-ci.md) documents
the exact-source integration verdict, downloadable production player, manual
build-only hardware packages, and separately authorized physical execution.
Before changing CI, read the [CI design contract](docs/ci/design-contract.md) and
complete the [contributor preflight checklist](docs/ci/preflight.md).

## NW-15 Original Procedural Films

See [Latchkey Protocol and Umbra Relay](docs/nw15/README.md) for editable scene/score
sources, separate Windows artifact roles, capture instructions and the NW-16
production gap report.

Native production scalability: [architecture decision](docs/architecture/0012-production-scale.md),
[resource and compatibility register](docs/scalability/limit-register-v1.md),
[short NW-15 studies and host measurements](docs/scalability/host-observations.md).
