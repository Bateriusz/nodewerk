# NW-57: delivery and rollout

Tracks [#240](https://github.com/Bateriusz/nodewerk/issues/240), the reviewed
[R2 design](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678384264),
and its independent [Astra](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678455550)
and [Sol](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678454012)
dispositions. The owner accepted the design and authorized implementation.
This branch is a draft increment, not a ready-to-integrate or deployed
distribution. The portable runtime and publication feasibility gates remain
open. Do not remove the last-known-good distribution, publish unverified
Studio assets, or bypass the engineering process.

## Manual playable demos

After adoption of the compatible workflow on main, synchronize the intended
open same-repository demo PR branch to the adopted control code, without
merging the artwork PR. Verify the complete local workflow/composite action
control closure against the adopted main definitions. Changed control code
requires independent admission/review before dispatch.

Open Actions > Production Demos > Run workflow and select the PR branch.
Inputs are data, not commands:

| Input | Meaning |
| --- | --- |
| pr | Open PR number, including Draft |
| source | Full current head SHA, identical to the selected branch |
| targets | Nonempty JSON array of registered demo IDs, no wildcard |
| profiles | JSON array of FHD, QHD, UHD; defaults to ["FHD"] |

Example (substitute the actual synchronized branch and its exact full SHA):

```sh
gh workflow run production.yml --ref <PR-branch> \
  -f pr=88 -f source=<full-head-sha> \
  -f 'targets=["sample.black-hole-gargantua"]' -f 'profiles=["FHD"]'
```

Motivating targets: #88 `sample.black-hole-gargantua`, #91
`sample.in-walks-barbarella`, #97 `sample.galloping-horse`. Each has its own
branch/source and must be dispatched independently. Re-read the current SHA
after synchronization; old recorded SHA values are not authorization.

The read-only caller authenticates source and PR before checkout. The planner
replays the exact dispatch against the actual tracked source catalog. Unknown,
empty or duplicate targets/profiles, invalid sources and fixture-only entries
are rejected. Windows build and Linux independent verification reuse the same
shipping producer and exact-source checks for only the admitted profile set.
The immutable final candidate archive has a name of the form
`candidate-pr-<pr>-demo-<key>-<extents>-<sha>-run-<id>-attempt-<n>`.
Intermediate production-input artifacts are not the independently verified
download. Extract the final archive and run the selected profile's
`nodewerk-player.exe` (native variant: use `common/nodewerk-player.exe` by
default). No toolchain or separate music file should be required for playback.
Actual visual/audio/RTX acceptance remains separate.

Automatic main production retains the complete catalog, the established
three-resolution plan/receipt role and original final artifact names. There
is no change to ordinary PR Build, integration, or historical film-local
qualification authority. A candidate run cannot qualify integration.
Retirement uses separate source-scoped main and run-scoped candidate
concurrency keys. Main admission, retirement and the planner are distinct;
read-only planning can overlap with retirement. Main delivery waits for
successful retirement and planning. Candidate delivery requires successful
planning and the expected skipped main-only retirement job. Existing
bounded native scheduling, single film link/cache writers and independent
Linux replay remain in use. No added WARP, full-resolution render or
reference-crop work.

## Deployment and authority prerequisites

The ordinary workflow token has contents/actions/pull-requests read scope;
candidate jobs must receive no secrets or write-capable credential. The
existing portable cache remains protected by exact hashes, ref isolation and
the main save guard. The separate `retire-main` job has no checkout and
receives a short-lived source-repository-only retirement App token from
environment `production-main-retirement`, restricted to branch main only,
not tags. Configure `NW_PRODUCTION_RETIREMENT_APP_ID` as an environment
variable and `NW_PRODUCTION_RETIREMENT_APP_PRIVATE_KEY` as an environment
secret; grant that App Actions write and Contents read only. Verify effective
permissions and denial on non-main refs with disposable runs before adopting.
Missing credentials cause main retirement to fail closed, not silently use a
writable ordinary token. Existing main shipping must not be disrupted by
activating this draft before those prerequisites.

The accepted R2 threat model trusts owner/coordinator and same-repository
workflow authors to dispatch reviewed control definitions. A malicious writer
able to dispatch arbitrary edited workflow YAML may request source-repository
GITHUB_TOKEN write scopes; a conditional job or read-only default is not an
availability sandbox against that actor. This is not a claim of isolation
against arbitrary malicious repository writers. The final publication
credentials must be separately main-only and scoped; enforce the protected
main and index ruleset, no force/deletion, and storage repository separation.
Do not place publication secrets in repository-wide variables or candidate
jobs. The storage repository `Bateriusz/nodewerk-studio-downloads` and
the protected `studio-downloads` index are proposed, not provisioned or live.

## Studio readiness spike

The initial Windows probe at head `9f1782f78856bd723ce2aada1c9debc530606ada`
([run 49152726477](https://github.com/Bateriusz/nodewerk/actions/runs/49152726477))
failed before portable launch: the stock NW-07 graph could not obtain a
canonical digest. Its two authored loop settings were rejected by native
NW-02's closed compiler-setting parser. The repair admits
`nw07_loop_ticks` and `nw07_loop_seconds` as optional positive unsigned
32-bit decimal declarations in both the native and Python graph readers;
if both exist, they must agree at the fixed 48,000 ticks/second. Their
authored values participate in semantic identity and native text/JSON
serialization. Absent keys remain absent, preserving the historical
encoding and golden-vector contract; the frozen NW-07 source itself is
unchanged. The focused probe now checks real native admission, canonical
and authoring output, JSON, changed loop identity, leading-zero spelling,
invalid declarations, and stock/portable edit/save/reopen identities.
The Python grammar regressions are in `tests/test_nw07_production.py`.
The original failing log did not print the native diagnostic; the cause
was identified by source inspection. Successful repeat hosted tests remain
required; no clean-host or physical GPU evidence is claimed.

The original draft included a manifest-bound real NW-02 helper scope and
ordinary GUI worker propagation/retirement. The corrected feasibility probe
passed [Windows run 49153630396](https://github.com/Bateriusz/nodewerk/actions/runs/49153630396)
(1 test in 25.75 s) and the [Ubuntu grammar regressions](https://github.com/Bateriusz/nodewerk/actions/runs/49153741517)
(7 tests in 0.53 s), at head 71c59f7e4a4020771df677d68d0f0ba855791a1c.
This proves the real relocated helper and package-host compile worker, not
redistributed Python/Tk or physical preview. The focused
Windows test uses the runner interpreter as an explicitly non-distribution
probe; it builds an authentic pinned helper, relocates the source/data and
DXC into a path with spaces, strips developer discovery, compares stock and
portable edited graph/package identity, exercises the actual PreviewDispatcher
worker compiling real NWP and stops before GPU execution. It includes
missing/changed/wrong-protocol helper and injection negatives. The read-only
file attributes and before/after inventory are not a full Windows read-only
DACL or clean-host Tk/CRT proof.

Run the existing PR Focused Tests workflow on the draft's exact current head:
```sh
gh workflow run pr-focused-tests.yml --ref <NW57-branch> \
  -f pr=<NW57-PR> -f source=<full-head-sha> -f runner=windows \
  -f 'tests=["tests/focused_nw57_portable_studio_smoke.py"]'
```

For the actual API atomic/no-op prerequisite, prepare a separate authorized
repository named `*-nw57-sandbox` with the proposed effective ruleset and
App installation. Owner creates protected `nw57-probe-main` and a distinct
fast-forward descendant `nw57-probe-next` (do not create `nw57-probe-index`).
Use only a short-lived source-index-scoped App token, supplied through the
`NW57_PROBE_TOKEN` environment variable without logging it. Run
`python tools/ci/nw57_ref_probe.py --repository <owner/name-nw57-sandbox> --confirm-disposable`.
It uses GitHub GraphQL updateRefs with force:false and expected OIDs,
tests wrong-beforeOid on a same-OID no-op, first creation, stale conflict,
fast-forward, old writer and denial of a real main-like change. It never
targets main or a real index and never deletes or forces refs. A misconfigured
sandbox may be changed by a negative test; stop and retain evidence.
No actual service invocation is claimed by this branch.

Still required before public Studio implementation/readiness: actual candidate
archive and license/CRT/Tk/DXC closure evidence, independent verification,
clean Windows and physical GPU acceptance, and scoped App/environment/ruleset
and atomic updateRefs service observations. Once those gates pass, implement
immutable asset publication/atomic index promotion as R2 specifies,
not a Diagnostic ZIP or mutable rolling asset. Standalone EXE authoring/export
retains its documented developer toolchain; portable launch/open/edit/preview
must not need it. Physical GPU preview remains separate. Update the actual
stable user link only after verified publication.

## Premerge portable Studio validation ZIP

The owner authorized a runnable candidate for local RTX validation before
integration. Use the already registered PR Focused Tests workflow; no new
permanent workflow, no Diagnostic Artifacts build, no public release pointer.
On the exact current NW-57 branch head dispatch Windows with:

```text
tests=["tests/focused_nw57_studio_distribution.py"]
```

The focused producer (`tools/ci/studio_distribution.py`) uses the existing
pinned Windows bootstrap and effective CPU/RAM allocator. Separate bounded
owners build the release-CRT authoring host (only required generated headers,
no full demo/player), build the authentic static-CRT NW-02 helper/golden
vectors, and acquire the pinned interpreter/DXC payloads. Runtime acquisition
uses the reviewed immutable Python 3.12.16+20261210 x64 asset 861536607,
SHA-256 837f8ea8a504336c523140a13ddb065572d31f7ed59098595b5dde1b549bc05d,
and exact immutable full companion asset 861536637 for licensing metadata.
The full companion pin is 44120753 bytes, SHA-256
94a457f11132c5e6d731a9074f0027fc8d7bc9f15c159b9f9d9b03747bef4b4a.
Both upstream digests and sizes are checked against downloaded bytes and
recorded. DXC is extracted from the NW-01 pinned
archive (reuse verified DXC.zip cache when present). No runner Python copying,
pip installation, SDK redistribution, Debug CRT or test digest. Preserve
upstream Python license metadata/texts and DXC license/notices; include only
required unmodified x64 release CRT files from the verified selected Visual
Studio's 14.44 redist subtree if needed. The receipt records the actual
redist version and hashes; public redistribution entitlement and closure
still require independent approval. A candidate failure must not substitute
an arbitrary runtime or copy DLLs from System32.

The package contains the isolated bundled interpreter, Tcl/Tk, DXC and
companion DLLs, native preview host/helper, source modules selected by
tracked local-import closure, explicit shader/schema/data categories and
the neutral NW-07 proof graph. Source bytes are read in one Git blob batch
and verified independently from the ZIP. A sealed exact inventory binds
every file and PR/head/tree/run/attempt. ZIP member confinement and byte
hashes, source identities, PE normal/delay imports and missing/changed
helper negatives are checked. Execute the actual extracted interpreter in a
relocated directory with spaces and a developer-free environment, check
Tcl/Tk GUI construction, real native host startup/usage, canonical graph
edit/save/reopen and real package-host NWP compile in the normal preview
worker. No device render, no WARP and no GPU evidence. The before/after
inventory is not a read-only DACL or pristine Windows machine proof.

Only after these tests succeed does the producer move the inner
`nodewerk-studio-pr-<pr>-<sha>-run-<id>-attempt-<n>.zip`, SHA256SUMS.txt
and studio-candidate-receipt.json into the generic focused evidence
directory. Download the existing run's focused-tests artifact, extract the
inner Studio ZIP into a new empty directory and launch
`Launch Nodewerk Studio.cmd`. Verify its SHA-256 first. The launcher admits
the manifest and uses only bundled interpreter/helper/DXC and a writable
local workspace. On the owner RTX machine open the neutral proof, request
a native preview, change material roughness, scrub the timeline, save and
reopen the edited graph; check actual image/readback and any diagnostics.
Optional vendor reconstruction and standalone EXE export still need the
separate developer route, not this Common portable editor candidate.

Use Ubuntu focused tests=["tests/test_ci_studio_distribution.py"] for
manifest/path/selection and acquisition-pin policy regressions. The
Windows candidate is a same-job readback and packaged launch/compile
witness, not independent publication qualification. No public latest link
is changed; the actual protected-ref API, release storage and credentials,
independent verification, clean-host/RTX and final R2 evidence remain
gates before a public Studio release.

### Candidate packaging and CI warning repair

The first full candidate run
[49155115244](https://github.com/Bateriusz/nodewerk/actions/runs/49155115244)
completed the pinned Python acquisition and both native builds but failed on
DXC license collection; no runnable ZIP was published. The exact upstream
DXC archive remains pinned to NW-01's existing SHA-256. Require all three
binary distribution licenses (LICENSE-LLVM.txt, LICENSE-MS.txt,
LICENSE-MIT.txt) and the x64 compiler/companion DLLs. Keep the consolidated
ThirdPartyNotices.txt from the verified ZIP when present; otherwise retrieve
the same release's original file from immutable source commit
416fab6b5c4ba956a320d9131102304da995edfc and verify its Git blob,
11256 bytes and SHA-256
19512a5d0a015ef16d167272c164da49a604614a786206212a80ad486ed0be6d.
Record the notice provenance and require all four texts in the final
inventory. Missing binary licenses are a hard failure, not a source fallback.
The exact three-license layout is independently described by SDL's consumer
of the same binary ZIP/hash:
https://discourse.libsdl.org/t/sdl-gpu-shadercross-add-directxshadercompiler-git-submodule-49/55452.
The pinned ZIP itself was not obtainable in the coordinator environment;
the next Windows run must observe its actual license inventory.

The three observed runs also exposed redundant MSVC option overrides,
an ignored standalone Studio toolchain-enforcement option, a pytest
assert-rewrite warning and obsolete JavaScript action runtimes. Preserve
/EHs-c- for player targets, inherited /EHsc for nonplayer authoring tools,
and the existing narrowly scoped quiet package-reader policy without adding
conflicting /W4 and /W0. The Studio configure includes the authoritative
ToolchainManifest check rather than accepting an unused flag. Register
the already-loaded controller plugin before pytest parses -p; workers
retain the explicit module argument. Use the supported Node 24/ESM
checkout v7, setup-python v7, github-script v9, upload-artifact v7 and
cache restore/save v6 on PR Build, PR Focused Tests and the shared Windows
bootstrap. Preserve permissions, exact checkout, cache keys/admission,
artifact archive naming and job scheduling; no warning filters or global
compiler warning suppression. These are targeted upgrades of the observed
workflow paths, not a repository-wide migration of unrelated workflows.
External transitive dependency deprecations must be checked in real reruns.

Repeat the exact-head Windows Studio candidate and Linux package policy
tests, plus the real xdist controller regression
tests/test_ci_portable_xdist.py::test_real_workers_audit_order_phases_and_private_paths.
Inspect PR Build and focused logs for D9025, unused CMake variables,
PytestAssertRewriteWarning, Node 20 and upstream Node deprecations. Do not
claim a successful ZIP, warning-free run or public Studio qualification
until observed. Existing R2 rollout holds still apply.

### Complete native dependency census

Windows run [49160761796](https://github.com/Bateriusz/nodewerk/actions/runs/49160761796)
confirmed the three DXC licenses and pinned upstream notice, Python acquisition,
and successful native builds. It failed on the first unclassified import:
`msi.dll` in `python/DLLs/_msi.pyd`. The simultaneous
[Linux run](https://github.com/Bateriusz/nodewerk/actions/runs/49160898186)
passed 31 tests, with a remaining rewrite warning for the already imported
`xdist.plugin`. The updated Studio-specific policy is in
`tools/ci/studio_dependencies.py`; the standalone player dependency
inventory is unchanged.

Source and binary review:
- CPython [3.12.16 _msi project](https://github.com/python/cpython/blob/v3.12.16/PCbuild/_msi.vcxproj)
  links msi.lib, cabinet.lib and rpcrt4.lib; the
  [core project](https://github.com/python/cpython/blob/v3.12.16/PCbuild/pythoncore.vcxproj)
  also links pathcch.lib. Reviewed the other PCbuild extension links and
  common project settings. Admit msi.dll and pathcch.dll as Windows inbox
  names, not package sidecars.
- The [pinned Python build](https://github.com/astral-sh/python-build-standalone/blob/20261210/pythonbuild/downloads.json)
  selects Tcl/Tk binary revision c807be2b19bafc06767b2ed8afec4d5f9a9553b2.
  Read the actual upstream PE import directories for tcl86t.dll
  (blob 400e079e5839f9d53fb50f0cc1372eb03bd9b47a), tk86t.dll
  (803ecdaad88dafd0a00a0e6e23a901d63cf497f2), tix84.dll
  (0abbfe1fd203caa7b2e930f774abe0e42688dffb) and zlib1.dll
  (2532af11931676e2fb0950a7308ba89bed9bc514). Their OS names are covered by
  the reviewed Studio policy. In particular, zlib1.dll is a bundled Tcl
  dependency, not an inbox Windows DLL. Release CRT imports must resolve
  app-locally. Reviewed the OpenSSL 3.5.10 VC-WIN64
  [link configuration](https://github.com/openssl/openssl/blob/openssl-3.5.10/Configurations/10-main.conf)
  as well.
- These source and upstream PE observations are not an observation of the
  complete pinned Python installation archive. The coordinator cannot
  download that archive in its local environment. The full actual staged
  dependency list is emitted by the next hosted Windows build.

Scan every staged .exe, .dll, .pyd and .drv, retaining separate normal and
delay import tables and every importing image. Continue through parse errors
and classify all edges in one pass. Distinguish the explicit Windows inbox
names, syntactically valid Windows API-set contracts, parsed local
package providers, missing approved release CRT files and blocked imports.
Case-insensitive provider lookup uses only the existing allowed package
search roots; an unrelated staged image cannot satisfy an import. Reject
debug/forbidden vendor imports, dynamic CRT on the Nodewerk native host/helper,
system DLL shadowing, malformed names and unclassified dependencies. Runner
System32 presence is diagnostic only; it never grants admission or authorizes
redistribution. The report lists all blocked names/importers together
instead of reporting a single missing DLL. Approved CRT copying remains
limited to the pinned release redist directory, with all missing files
prechecked before each batch; only newly copied PEs are parsed again.
The final closure, including all observed required system names and
API sets, is sealed in the Studio manifest. ZIP readback independently
recomputes the complete classification and rejects any mismatch.

A source/run-bound `studio-dependency-audit.json` is retained under the
existing focused evidence directory even when closure fails. It records
all scan passes, blockers, missing CRT members, and diagnostic system-file
presence. It is not a playable package, physical test or publication
receipt. Keep the existing single candidate build with independent parallel
native/input owners. No extra permanent workflow, new render or warning
filter. The controller registers the already-loaded local filter and
xdist.plugin as objects before processing -p; the worker invocation keeps
both explicit plugin names. Real-worker regression exercises fresh and
preloaded xdist paths.

## Evidence and rollout

Use existing focused Linux tests for the shipping plan/receipt and workflow
guards; retain applicable exact-source required integration and independent
final reviews. No fixed latency target. Compare actual phase/worker logs and
the measured NW-56 baseline in R1; retain claim boundaries. Remove disposable
focused proof/probe paths before final integration unless reviewed as durable
generic regression tooling. New manual workflow entry point requires initial
default-branch registration. Generate actual FHD candidate packages for all
three motivating PRs after adoption and synchronization and provide immutable
download links. Do not merge any demo PR to get playable packages.
