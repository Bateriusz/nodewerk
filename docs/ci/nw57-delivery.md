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

The current draft includes a manifest-bound real NW-02 helper scope and
ordinary GUI worker propagation/retirement. It does not redistribute Python,
Tcl/Tk or DXC and does not publish an executable Studio package. The focused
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

Still required before full Studio implementation/readiness: actual immutable
upstream Python 3.12.16+20261210 x64 asset ID/hash, redistribution and Tk/CRT/DXC
inventory/license closure; successful Windows feasibility probe; scoped
App/environment/ruleset and atomic updateRefs service observations. Once
those gates pass, implement complete independently verified portable Studio
archive and immutable asset publication/atomic index promotion as R2 specifies,
not a Diagnostic ZIP or mutable rolling asset. Standalone EXE authoring/export
retains its documented developer toolchain; portable launch/open/edit/preview
must not need it. Physical GPU preview remains separate. Update the actual
stable user link only after verified publication.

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
