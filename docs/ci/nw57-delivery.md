# NW-57: delivery and rollout

Tracks [#240](https://github.com/Bateriusz/nodewerk/issues/240), the reviewed
[R2 design](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678384264),
and its independent [Astra](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678455550)
and [Sol](https://github.com/Bateriusz/nodewerk/issues/240#issuecomment-7678454012)
dispositions. The owner accepted the design and authorized implementation.
The owner subsequently narrowed NW-57 to Actions artifact delivery only.
This supersedes the R2 external storage, release and index design. The PR
remains Draft until applicable review, CI evidence and readiness are recorded.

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
Main workflow and reusable-caller concurrency use the existing source-scoped
shipping groups only for a main push. Candidate runs use separate run/attempt
groups that never cancel another run, including when a dispatch requests the
same SHA. Only the original main planner may retire older admitted main runs,
and it rechecks current main before any cancellation. Candidate jobs never
depend on retirement. Existing bounded native scheduling, single film link/cache
writers and independent Linux replay remain in use. No added WARP,
full-resolution renders or reference-crop work.

## Deployment and authority prerequisites

This branch alignment does not activate candidate dispatch. The coordinator
must release an exact reviewed workflow revision before any attempt. The
workflow and candidate verifier have no release repository, App integration,
environment, secret or write-enabled candidate credential. The existing main
job uses only its scoped workflow token for freshness-checked retirement. The
reviewed candidate jobs are read-only and use no persisted checkout
credentials; this is not a sandbox against an arbitrary rewrite of executable
workflow YAML on another same-repository branch. Stronger arbitrary-branch
isolation requires a separate trusted-main design.

The candidate verifies the original upload ZIP by exact service ID, bounded size
and SHA-256, with a successful upload step in its own producer/job/attempt
window, before opening any member. The separate Studio producer transfer uses
the same job/step/time contract. No successful receipt or normalized download
substitutes for the original ZIP. Candidate linked-film replay checks every
source-demanded typed program against its actual sealed slot, including films
without an RPT5 stencil role. Candidate profiles are exactly the canonical
requested subset; ordinary main still qualifies FHD, QHD and UHD.

## Main Studio delivery


The owner-reported local RTX checklist and the independently received
candidate archive are recorded in
[PR #241](https://github.com/Bateriusz/nodewerk/pull/241#issuecomment-7680549403).
The passing Windows candidate run 49162373892 and Ubuntu run 49162542349
qualify the reported local/hosted candidate scope, not a future integrated
source or a future final main artifact. All three original DXC licenses, upstream
notice, Python/Tk and 54 PE images/385 import edges passed the actual
candidate census. No additional app-local CRT was required.

The automatic route is implemented inside the **existing Production Demos**
workflow. The Studio Windows producer waits for the main plan job to succeed
and confirm exact merged-main eligibility, including its retirement and demo
planning steps. It then runs independently of shared demo preparation and
the demo matrix. A failed or ineligible main plan prevents Studio delivery;
a failed demo preparation or demo build does not by itself block it. The
Studio verifier requires both the main plan and the Studio build. The Windows
job calls the same portable producer used for the successful candidate (no
second Studio compile, full demo build, GPU/WARP execution or extra workflow).
The main runtime/receipt role is nw57.studio-main.v1 with pr_number=0,
actual main push event, source SHA/tree/ref/repository/run/attempt; a
focused candidate retains its original role and cannot be promoted. Main
ZIP name is nodewerk-studio-win-x64-<source>-<zipSHA256>.zip.

An independent Ubuntu job authenticates the exact successful studio-build
job from that Actions attempt, the artifact ID/name/API digest/size and
the actual downloaded outer ZIP. It checks all inner entries, exact Git
source blobs, manifest, launcher/readme, PE ordinary/delay closure, producer
receipt and packaged GUI/compiler smoke. It separately acquires the exact
pinned CPython runtime/license companion and DXC archive/notice, checks
their hashes and every retained upstream member against the sealed ZIP;
it never executes archive code. Extra producer-only CRT bytes require a
reviewed independent redist pin before delivery (the qualified payload
needed none). The verifier retains only the checked ZIP, checksum and
nw57.studio-verified-main.v1 receipt. No artifact selection by latest name
or candidate receipt reuse. The verifier's external-byte acquisition is
independent by design, not another native build. Already-compressed inner
ZIPs transfer at compression level zero. Stage deadlines and existing
bounded adaptive owners remain; no fixed latency objective.

The verifier is the final delivery job. It rechecks current main immediately
before uploading the verified ZIP, checksum and receipt as
`nodewerk-studio-win-x64-<source>-run-<id>-attempt-<n>` with 14-day retention.
No release, storage repository, mutable index, additional publication
credentials or promotion job is used. The producer artifact is intermediate
evidence and is not the final package. A failed or stale run cannot overwrite
a previous verified artifact; existing successful artifacts remain available
until their retention expires. Reruns have a different attempt identity.

Download from [Production Demos](https://github.com/Bateriusz/nodewerk/actions/workflows/production.yml):
choose a main run with successful studio-verify, open its summary link or
Artifacts, extract the outer Actions archive and the inner Studio ZIP,
then run `Launch Nodewerk Studio.cmd`. Windows x64 only; the portable editor
and package-host preview do not need an installed development toolchain.
Standalone EXE generation still uses the documented developer toolchain.
The final artifact is offline-verified, not a new physical GPU qualification.

The previous candidate evidence remains available in the linked PR and
Actions runs. The exact upstream pin, three DXC licenses, PE census and
no-extra-CRT observation are retained; do not broaden redistributable inputs
without a reviewed pin and applicable licensing evidence.

## Manual demo rollout after adoption


The existing Production Demos manual trigger is registered only when the
reviewed workflow is on default main. Do not attempt to dispatch the new
trigger on the draft before registration. After owner-authorized adoption
and synchronization, re-read each live open same-repository PR's exact
head SHA and independently review the transitive workflow/action control
diff before dispatch (normally match adopted control definitions). Use
the selected PR branch itself, never main with a substituted checkout.
Three independent runs can proceed in parallel, FHD by default:

| PR | Registered target |
| --- | --- |
| #88 | sample.black-hole-gargantua |
| #91 | sample.in-walks-barbarella |
| #97 | sample.galloping-horse |

Inputs: pr=<number>, source=<full current PR head>, targets=["<target>"],
profiles=["FHD"]. Use QHD/UHD only if explicitly requested. The reused
production native/export/independent replay must retain actual standalone
EXE, authored audio and receipt for the selected demo/profile. Report the
exact final immutable candidate artifact links only after actual successful
verification; do not merge artwork PRs just to obtain downloads.

The exact-head focused verification includes tests/test_ci_studio_release.py,
tests/test_ci_studio_distribution.py, tests/test_ci_workflow_separation.py,
selected candidate-plan tests in tests/test_ci_production_distribution.py,
and the focused runner classification regression in tests/test_ci_development.py.
Run tests/focused_nw57_studio_distribution.py with runner=windows for the
actual portable producer smoke. A Linux selection of a declared Windows-only
module must fail at classification, not at an unexpected pytest skip.
Remove disposable focused proof paths before final integration according to
NW-56 and retain the evidence. Actual main build/independent replay and
manual demo delivery remain post-adoption evidence, not synthetic proof.

## Evidence and rollout

No fixed latency target. Compare actual stage logs, runner allocation and
the measured NW-56 baseline; keep independent evidence and peer delivery.
Record applicable redistribution, clean-host and physical acceptance
separately. Obtain independent Astra/Sol review, exact-head integration
and owner authorization before merge. The main retirement path uses only the
`plan` job's job-scoped `actions: write` workflow-token permission on an exact
eligible main push; candidate jobs remain read-only. Effective service
permission and negative evidence that candidate or foreign runs cannot retire
production runs still remain required before adoption. This Actions-only
route does not provision a separate environment or App. Do not merge the
three artwork PRs merely to obtain playable packages.
