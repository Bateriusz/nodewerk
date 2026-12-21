# NW-58: developer EXE preflight and stock compiler handoff

Status: proposed High-risk DESIGN R2.1 addendum for [#277](https://github.com/Bateriusz/nodewerk/issues/277), not
implementation readiness. Extends [R2 §B/C](studio-export-design.md) only where
an admission predicate or a stock boundary needs specifying. Source baseline:
main `22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3` and Draft
`7fc5b70ff5ec8ae1ba01537d8a89f6407e644b32`. The [scoped settings approval](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7752667509)
is not approval for executing this design. The [fixture-custody HOLD](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7751538823)
does not change. This design does not select a Windows run, authorize a writer,
change a CI/workflow gate, or qualify Studio, a display, or a release.

## 1. Explicit routes and authority

The request policy already separates four action/kind routes. Run no compiler
probe from Settings open, startup, graph open, route inspection or selecting
EXE. Use the existing status for a known portable session; for a developer EXE
without a result show **not checked**, not **toolchain missing**. Only the
explicit non-building Check below can initiate developer tool observations.
It is separate from target/source admission and grants neither.

| Authority | What the first Studio developer route requires |
| --- | --- |
| [NW-01 manifest](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/benchmarks/toolchain-manifest.v1.json#L4-L55), [provisioning source pins](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/toolchain-sources.json), [reported DXC identities](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/tool-version-identities.json) | Exact checkout manifests, not a GUI duplicate. Current selected route is `msvc-ltcg` (`Hostx64/x64`), not the retained LLVM alternative. The installation package pin and the compiler/linker banner pins are different values. Version tokens must be exact; a matching substring or filename is not a trusted origin. |
| [NW-01 activation and assertions](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/Nw01.Windows.psm1#L548-L680), [developer-shell entry](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/enter-build-env.ps1#L15-L31) | Check the selected registered Visual Studio instance and pinned package; verify first `cl.exe` and `link.exe` in the captured `PATH` are the instance-owned `bin/Hostx64/x64` members before either can run. Check versioned SDK/UCRT roots and x64 `rc.exe`, and the ordered first required `INCLUDE`/`LIB` inputs (including MSVC, UM/shared and UCRT). Match existing Windows assertions/SDK list and x64 PE evidence, not just version environment strings. Report PortableGit's `link.exe` as a foreign first match; do not invoke it or search past it. Studio never activates or repairs the caller's environment. |
| [CMake manifest](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/cmake/ToolchainManifest.cmake#L133-L205), [effective tool checks](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/cmake/ToolchainManifest.cmake#L210-L294), [presets](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/CMakePresets.json) | Admit absolute pinned CMake/Ninja images and use their bounded `--version` probes. Select the stock `nw07-release` Windows route and supply the admitted Ninja as `CMAKE_MAKE_PROGRAM`; pass admitted absolute compiler/linker/resource-compiler and DXC intent where the existing route permits it. The generated cache has to confirm those exact effective choices before any specialized target build; a toolchain file can override a requested executable. |
| [NW-02 compiler boundary](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1735-L1777), [sealed helper verifier](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1932-L1962) | Reuse the stock x64 authority and golden field-digest protocol, not a filename/ambient CLI or Python/test digest. The current resolver returns a lossy `None` and reads `os.environ`; lift observation/predicate details behind an injected read-only facts interface rather than probing the live Studio environment from inside the form or trying to infer why `None` occurred. Consume one admitted helper and one successful golden check per operation. |

The initial authority applies to an ordinary user on a supported checkout with
tools previously provisioned through the pinned route. Missing or stale
provisioning evidence is not fixed by finding a same-name executable. For
portable upstream archives, the pinned archive SHA-256 identifies the
distribution, not each installed member: bind CMake, Ninja, and the DXC trio
to matching authenticated member evidence (verified local archive members or
existing independently verified installation receipt). Use installed Visual
Studio/SDK ownership evidence from the selected registered instance and its
expected platform roots; path aliases, an unverified local replacement, or
an unknown layout do not pass merely by reproducing a banner. Bind resolved
member identity and SHA-256 both when admitted and immediately before use;
native races beyond the reviewed ordinary-user tool-root boundary stay
unsupported. No fetch, install, updater request, inherited override or
permission elevation is part of preflight. Do not claim that a path/hash
sample alone freezes an external installation.

### Pre-configure custody: a cache readback is not admission

Stock [`project(... LANGUAGES CXX)`](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/CMakeLists.txt#L1-L13) runs
before `ToolchainManifest.cmake`. Compiler-ID/try-compile code and toolchain
scripts can already execute by the time the manifest checks run. Scene
export also [inherits configured toolchain fields](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw05_export.py#L1832-L1890).
Authorize no configure until a separate pre-launch record identifies:

- **Exact stock source and CMake modules.** Admit the selected checkout
  revision and `nw07-release` Ninja preset, with an application-owned source
  view whose reachable scripts and declared inputs cannot drift during use.
  Bind root `CMakeLists.txt`, reviewed project modules and their transitive
  includes/subdirectories, deferred commands and resources (including the
  manifest, profile, shader-generation and dependency modules), the exact repo
  `cmake/toolchains/msvc-x64.cmake` and manifests. Bind CMake itself and its
  matching module/data tree. The stock `nw07-release` preset has no includes
  or inheritance; refuse unexpected executable inputs or any
  `CMakeUserPresets.json` in the actual configure source view
  ([CMake preset inputs](https://cmake.org/cmake/help/v3.30/manual/cmake-presets.7.html)).
  A live checkout HEAD, clean-status flag or post-configure cache hash is
  not proof of executed bytes. No unreviewed includes, package registry,
  dependency bootstrap or network fetching. Refuse when input custody
  cannot be proved; this document does not authorize creating an owned
  Windows source view.
- **Fresh invocation, no inherited code.** Bind the exact stock command recipe,
  fixed allowlisted `-D` values and captured child environment before launch.
  Reject caller argv, `-C` scripts, foreign toolchain, project/include hooks
  (`CMAKE_PROJECT_*INCLUDE*`), rule overrides, compiler launchers, dependency
  providers, and uncontrolled module/registry/program search. Use a fresh
  exclusive build root without inherited cache, generated scripts, Ninja
  rules or response files. For a scene, the existing template cache is only
  comparison evidence; it never chooses what to execute. Reject foreign,
  unresolved, fast/test, inconsistent or unexpected template/build settings
  before running CMake or a shader; do not silently substitute, and never
  configure inside the template tree. An opt-in stock adapter will be
  needed where the current path cannot express these checks.
- **Actual executable child closure.** Bind absolute `CMAKE_COMMAND`,
  `CMAKE_MAKE_PROGRAM`, selected MSVC `CMAKE_CXX_COMPILER`/`CMAKE_LINKER`,
  and the versioned SDK's x64 `CMAKE_RC_COMPILER` and `CMAKE_MT`
  (`mt.exe`). Bind `CMAKE_AR` to `lib.exe` from the same
  `Hostx64/x64` MSVC package. CMake 3.30.2
  [finds the MSVC helpers](https://github.com/Kitware/CMake/blob/v3.30.2/Modules/CMakeFindBinUtils.cmake#L62-L83)
  and its [MSVC rules](https://github.com/Kitware/CMake/blob/v3.30.2/Modules/Platform/Windows-MSVC.cmake#L340-L355)
  can invoke manifest/resource tools via `vs_link_exe` and archive
  static targets with `CMAKE_AR`. Stock [Nodewerk declares static
  targets](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/CMakeLists.txt#L295-L339). Include effective aliases
  (such as compiler-specific archiver), the approved Windows system command
  processor where invoked, DXC trio and the exact `Python3_EXECUTABLE` and
  scripts where the [shader/header](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/cmake/CompileShaders.cmake#L1-L57)
  or [dependency rules](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/cmake/DependencyCheck.cmake#L1-L33) use them.
  Omit a helper only with route-specific proof of non-use across configure,
  try-compile, regeneration and build; a failed lookup or one run without it
  is not proof. For the first narrow route require the known MT/AR tools.

Reject a missing/foreign helper, unexpected executable input, unknown module
or stale receipt before launching even stock CMake. Retain the effective
cache/child-command check as a second guard after admitted configure. Bind
the same tool and script origins before building or regenerating; do not
compile when the effective MT/AR or any other relevant tool differs. Absolute
argv and the existing post-configure checks are not a pre-launch boundary.

### Clean Windows Package is a separate capability

Package never calls the developer resolver, CMake/Ninja, VS/SDK discovery,
or the developer helper builder. For the planned verified NW-57 runtime
adapter, the exact portable distribution's [install verification and admitted scope](https://github.com/Bateriusz/nodewerk/blob/c59f724c6daf73aeb09ec8099672b596cadc0bd1/tools/studio_runtime.py#L181-L243)
and [bundled DXC member selection](https://github.com/Bateriusz/nodewerk/blob/c59f724c6daf73aeb09ec8099672b596cadc0bd1/tools/ci/studio_distribution.py#L363-L389)
supply absolute `dxc.exe`, its two admitted sibling DLLs, and the verified
native digest helper. Carry those identities and the admitted helper scope
into the worker; no `PATH` fallback, checkout provisioning metadata, SDK
resource compiler, or external C++ compiler. Missing/wrong DLL or missing
digest scope means incomplete portable capability; fail with the portable
runtime remedy, not advice to install developer tools. Before #241's
approved integration the adapter is absent, not a reason to import
Draft-only APIs unconditionally. Its [current smoke](https://github.com/Bateriusz/nodewerk/blob/c59f724c6daf73aeb09ec8099672b596cadc0bd1/tools/studio_runtime.py#L284-L331)
covers compile-only **preview**, not NW-58 production Package acceptance.
The future Package adapter still uses the production package entry points
from R2 §B, not that preview exporter or the template-based scene exporter.

## 2. Staged preflight and exact handoff

### Explicit Check entry (no export action)

The existing form refuses EXE Apply under `NOT_CHECKED`; Apply cannot be the
only way to start preflight. Provide a separate explicit **Check developer EXE
prerequisites** intent. Do not start it on settings open, startup, selecting
EXE or graph changes. The first implementation-sized increment models only
this handoff using fake typed observations:

- Explicit Check enters a fresh EXE-only `CHECK_PENDING` operation, including
  a deliberate retry after a terminal refusal. Bind operation ID, action/
  graph kind, active graph/edit generation, exact route selection, checkout/
  manifest and activation observation identities, work window and
  cancellation. It may carry an unopened or not-yet-selected template hint;
  it is not acceptance of a template, target or export request.
- Pending can observe tool metadata and later perform only bounded,
  admitted **non-building** probes. It must not compile a helper or shader,
  configure CMake, create a package, or request publish. Refusal, timeout,
  cancellation or supersession is terminal and revokes pending READY
  regardless of a later probe response; a check cannot mark cancellation
  clean when child/pipe retirement is unconfirmed.
- Successful observations bind an operation-bound check receipt to that exact operation.
  Map to the advisory `DeveloperPreflight.READY` only for validating that
  request, not as a global or persistent ready state and not as authority
  to compile. Reject stale or changed generation, route, activation, pins,
  identity, receipt or work window and require another Check. A separate
  explicit EXE continuation may then validate all required options, admit
  the selected source/template and proceed to helper preparation below.
  A valid Check never starts that continuation automatically; real EXE still
  refuses a required template that is missing or not admitted.
- Package does not enter this state machine. Pending/cancelled/unsupported
  EXE checks neither block Package nor grant it any EXE capability; Package
  does not invoke or consume the developer check.

### Admission and future execution stages

1. **Pure decision surface first.** A private request-policy adapter consumes
   typed observations supplied by an observation-only test seam (launch kind,
   graph kind, pin contract digest, registered selection, first-match/PE/
   provenance results). No discovery, hashing, executable launch, scratch
   creation or Tk changes in this first implementation-sized increment.
   Return a field/phase/reason, not shell text or a trusted path. Use
   `unsupported_host_or_route` for unsupported OS/architecture/route;
   `portable_studio` for the supported developer handoff from portable mode;
   `missing` only for a proved absent required component; `not_activated`
   for a known installed pinned toolchain missing the active x64 context;
   `foreign_first_match`, `wrong_version` and `wrong_architecture` for
   observed mismatches; `unverified_identity` for evidence too incomplete
   to distinguish absence from inactive/foreign; and preserve actual probe
   failure, timeout, cancellation and uncertain retirement separately. Map
   them to the existing settings statuses without forging readiness. Package
   bypasses this admission entirely.
2. **Later bounded Check observations.** The explicitly started Check worker
   captures one case-insensitive Windows environment and ordered search
   lists, using only reviewed absolute source/tool paths. Disable or reject
   tool argument/env injection (`CL`/`_CL_`, `LINK`/`_LINK_`, external
   CMake generator/toolchain/search overrides and test/hosted digest
   selectors); preserve the admitted activation variables and system needs
   in each child environment rather than mutating global `os.environ`.
   Inspect provenance and the actual first resolved binaries before launch.
   Version probes do not configure/build and run in owned scratch; the compiler's
   [x64 banner contract](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1800-L1817)
   names the accepted help probes and the special bounded LINK help status
   with the exact native banner. Use the checkout's exact DXC report
   identities and checked sibling DLLs; the [stock DXC verifier](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L3834-L3851)
   alone uses a substring pin and is not authority for this check.
3. **Prove the canonical helper before shaders, only after explicit EXE
   continuation.** Use the [stock explicit
   compile/link arguments and golden check](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1819-L1848)
   where supported, in private scratch: no ambient PATH helper,
   inherited process-global cache, CI-delivered helper, or caller's template
   directory. A cold helper build is the only allowed preflight
   compilation; it creates private object/EXE/golden-check files and
   must be described as preparation, never as a successful Check or package.
   The check-only worker is never allowed to build the helper.
   Reuse one verified helper within the operation; do not repeat its golden
   check through both wrapper layers. Bind source/golden bytes, helper
   SHA-256, active tool/SDK evidence and the digest runner context.
   The current [digest consumer](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1976-L2005)
   directly calls `subprocess.run` even with the verified context;
   [DXC](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L3760-L3816) also has discovery
   and direct process calls. An admitted path is not a supervised command:
   the later scoped handoff must cover these launches under the same owned
   command boundary before wiring Studio.
4. **Build only with the admitted receipt.** Keep a private, operation-scoped
   receipt with exact checkout/manifests, mode, closure identities, admitted
   absolute images/hashes, environment identity, helper/golden result and
   the monotonic work-window identifier. Recheck tool/dependency identities
   before handing the same explicit environment and binaries to the existing
   stock paths. Reject changes, unowned scratch, stale options and CMake
   effective-image drift rather than falling back to fresh discovery. For
   composition EXE, [`film_executable.link`](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/film_executable.py#L247-L324)
   currently exports assets before two bare CMake calls; use an opt-in
   admitted command/config seam at that edge and retain stock embedded
   package verification. For scene EXE, the [stock specialized builder](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw05_export.py#L1922-L2069)
   inherits template CMake/cache choices and can build in the template tree:
   the Studio adapter must match admitted choices and use a separate
   application-owned build root, treating the configured template as read-only
   closure input. Reject unsupported templates/settings; do not duplicate
   film/scene compilation, write existing template/cache trees, or change
   behavior for the existing CLI and hosted callers that omit the Studio
   seam. Neither this admission nor the receipt authorizes final publication.

## 3. Work limits and evidence gates

- An inert Settings view remains immediate; the EXE worker publishes bounded
  progress for admission, version probes, helper build/verification, and
  explicit terminal outcome. Check independent tool/input metadata without
  serial helper rebuild or repeated whole-tree inventories. Dependent work
  orders identity before any probe and tool proof before the single helper
  build. The first proposed native work stays serial per operation only
  while testing a single custody/retirement route; parallel version checks
  require reviewed isolated child/pipes with the same parent window,
  not a new unowned executor. Capture actual per-phase and retirement
  timings before selecting workload bounds; no arbitrary production time
  target and no resetting a deadline at a stage handoff.
- Future native command ownership reuses the neutral admission/pipe/job
  retirement kernel of [bounded_build](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L372-L454)
  under its separately reviewed Studio policy. Do not pass fabricated
  `GITHUB_ACTIONS`, CI attempt inputs, or reuse the hosted MSVC exemptions.
  Begin no work if job ownership cannot be proved. Cancellation before
  handoff stops further probes or shaders, terminates/drains only owned
  descendants, preserves the first failed phase and disallows successful
  receipt when retirement is unconfirmed. Keep scratch quarantined under
  R2 until safe retirement. Close/New keeps its established digest scope
  until children and pipes retire. Ordinary path checks do not replace
  Windows filesystem admission or the existing fixture HOLD.
- **Portable first increment:** independent Package result with every EXE
  refusal, lack of MSVC/SDK/CMake/Ninja and no developer resolver calls;
  portable wrong/missing bundled DLL/helper; exact owned x64 positive
  observations and lookalike PortableGit shadow; missing versus inactive
  versus unverifiable; wrong SDK/UCRT/headers, foreign resource compiler,
  a forged same-version executable, wrong versions/ABI and identity change
  between snapshot and handoff. Negative configure inputs: user presets or
  foreign include/toolchain/hook, reused build cache, wrong CMake modules,
  unknown or foreign template configure field, missing/foreign x64 MT and
  MSVC AR, and post-configure effective MT/AR mismatch despite an admitted
  launch. Distinguish **refused before configure** from **configured, no
  build**. Exercise explicit NOT_CHECKED → CHECK_PENDING → success without
  auto-continuation, no worker on form open, refusal/timeout and cancellation
  including late READY, stale operation/activation and independent Package
  bypass. Capture first fault and unconfirmed retirement from fakes.
  Assertions must show no compiler, fixture writer, package stage or
  native launch in this portable scope. Fresh private dummy inputs only;
  no neutral test can stand in for native command/loader evidence.
- **Later Windows proof, not requested here:** read live CI classifications
  and adopt the smallest already-supported exact-source focused lane after
  independent DESIGN review, ownership and launch authorization. Use a
  neutral staged scene and composition; compare a clean portable Package
  result without developer tools/SDK with genuine pinned checkout EXE
  preflight positive and purposely mismatched selected tools. Measure
  phase costs and immutable identity evidence, assert no package stage
  before rejection and no surviving child or foreign writes after cancel.
  Actual ordinary-account behavior remains distinct from hosted Windows
  mechanism evidence. Physical/display, native writer and overwrite tests,
  CI/Ready/merge, coordinated user tasks, and changes to #241 are all
  outside this addendum.


## 4. Informational Studio command (independent increment)

**File > EXE export availability…** explains the developer handoff without
running a Check. It reads only the current document kind and the request
policy's `NOT_CHECKED` presentation state. It cannot grant `READY`, choose
a write target, start or discover tools, mutate project/settings, or call either
export route. A composition keeps its linked score. Package and preview remain
independent; the existing export actions, including legacy directory behavior,
are unchanged. Cold GUI import does not load the export policy or composition
reader for this command. On an open document the callback uses the same
composition predicate as the existing timeline; it does not duplicate the
graph-kind rules.

The registered callback has neutral, display-free tests for scene, composition,
no document and a positive result from a substituted planner. Test doubles
refuse tool discovery, file operations and export calls. These controls do not
qualify native Tk/DPI behavior, installed-host authority, no-clobber publication,
actual Package export on a clean Windows host, or developer EXE creation. The
positive Check and publication gates above remain separate. No workflow,
compiler, or distribution changes are needed for this command.
