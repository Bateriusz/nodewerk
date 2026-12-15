# NW-58: exact focused mechanism fixture and independent reception

**Proposed High-risk DESIGN only; HOLD on implementation and Windows execution.**
Applies to [#277](https://github.com/Bateriusz/nodewerk/issues/277) and existing
[Draft #294](https://github.com/Bateriusz/nodewerk/pull/294). Source examined:
main `ddefa59378a6fd7e5fa42d28e7fcecec14167d06`, Draft `c11194d77054ac29748f98e86f43be48e627bd78`.
This narrows [the approved supervision design](developer-exe-check-supervision.md)
after [exact portable CODE acceptance](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7753888300).
It does not authorize a launch, dispatcher use, test provisioning, receiver
implementation, Studio wiring, or draft transition.

**First missing authority:** an independently verified, already available
Windows x64 CPython installation with the exact patch, interpreter and loader
bytes and supported startup closure, plus an admitted existing working
directory for the actual hosted owner. The stock dispatcher selects
`actions/setup-python@v5` with a **3.12 series**, not a patch, executable digest
or manifest for an installed layout. The action can select a cache entry or
obtain a package; neither its version string nor cache provenance alone
attests the executed bytes. [Stock Python setup](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/.github/workflows/pr-focused-tests.yml#L60-L75);
[upstream version and cache behavior](https://github.com/actions/setup-python/blob/main/docs/advanced-usage.md).
A later reviewed immutable source+literal/launcher byte record and an
independently reviewed receiver are also absent. Do not invent a version,
compiler output, digest, special runner or invocation. No release of the
[withdrawn pathname fixture](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7751538823).

## 1. One disposable test, stock host, frozen selection

Reserve `tests/pr_focused/nw58_supervised_check_fixture.py::test_explicit_nw58_supervised_check_fixture`
as the **only** prospective nonparameterized selector, owned by this PR's
temporary proof author. It does not exist at the examined revision. No module
glob, alternative selector, registry declaration, user command argument,
parallel pytest lane, temporary workflow, repository option, or product test
family change. Before any later release, verify ordinary pytest does not
auto-collect this path, including via any repo-added collector or test
import; the existing `tests/conftest.py` remains part of the explicit
selected-run closure. Keep the already reviewed `tests/test_nw08_check_fixture_policy.py`
as the durable, normally collected `nw08` controls, not as the executable
mechanism fixture. The stock
[disposable lifecycle](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/docs/ci/design-contract.md#disposable-focused-test-lifecycle-nw-56)
applies to every temporary launcher, receiver, config and test path.

The planned JSON **data value**, not a dispatch instruction, is exactly
`["tests/pr_focused/nw58_supervised_check_fixture.py::test_explicit_nw58_supervised_check_fixture"]`.
The existing
[Windows selector classifier](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/ci/development.py#L216-L252)
routes a singleton absent from any isolated declaration to `native-serial`.
The existing [generic workflow](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/.github/workflows/pr-focused-tests.yml#L28-L93)
selects `windows-2025`. The expected `native-serial` branch runs the stock
[Windows build composite](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/.github/actions/windows-build/action.yml)
before test execution. This is **not** a no-tool hosted job: the composite
may restore/provision pinned tools, activate them and run its doctor. There
is no compile, DLL/helper build, configuration/doctor invocation, compiler
execution or GPU use by our fixture itself. Proposed fixture adapter:
reviewed CPython-stdlib Win32 bindings to the already approved process
boundary only; no new PE, third-party wheel, compiler/linker selection or
Windows SDK tooling for the fixture. Normal stock setup remains untouched,
and its prerequisites/cost must be separately allowed. If the available
lane would require unapproved install or setup, remain on HOLD; never
bypass the composite or disguise the selector as an isolated class.

Read-only Git blob comparison at the named main and Draft:

| Guarded existing input | Same exact Git blob on both refs |
| --- | --- |
| `.github/workflows/pr-focused-tests.yml` | `76eef151cec35071e09d79fc0e2083a0c3e3d35d` |
| `.github/actions/windows-build/action.yml` | `d4d3c3d8b5c40b7bb11654b19f2994e6429eb758` |
| `ci/focused-workloads.v1.json` | `d2e498d455f8cc2f074a2098687813715bf20036` |
| `tools/ci/development.py` | `e1df41d35aa3e86cb1702551e2ccb0f22c762f6b` |
| `ci/portable-pytest-requirements.txt` | `72cc3b56550956d935740c26cb6ef257f8820339` |
| `tests/conftest.py` | `37cf228bdb1c3d854686cd488a5cff0bb2f9b730` |
| `pytest.ini` | `e16fccc770485fe5d39a51b0ee9303ec78f50d20` |

These exact values make the inspected behavior reviewable, not an Actions
attempt, dependency pin audit, or a guarantee the future ready head is
unchanged. Re-evaluate the relevant transitive scripts, action references
and actual resolved runner dependencies on the later candidate before any
dispatch. The action's activation/cache result is *not* CPython authority
and is not a fixture compiler receipt. The official producer module for
this plan is absent; the stock hosted [bootstrap process smoke](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/ci/bounded_build_smoke.py)
uses a different ownership protocol and must not be counted or reused as
this create-time Job proof.

## 2. Preconditions and exact authority record

A later coordinator must store a **frozen pre-dispatch record** in the
existing scoped PR decision, without expanding any `workflow_dispatch`
input or storing personal data. Include the exact repository and source
ref `refs/heads/dot/nw58-studio-export-design`, PR 294,
then-current reviewed full head/checkout tree and selected base, exact
singleton JSON bytes and Windows runner/lane, the test/launcher source
closure, the independent receiver source revision, all expected compiled
or interpreted input identities, and the approved bounds below. Label
fixture-compiler output **not applicable**: the only executable fixture
image is the exact approved pre-existing interpreter. Do not point this
record at this design SHA as though the future selector exists. Record
later run ID, attempt and job ID from Actions into its own immutable
attempt instance. Never fill “expected” values from that attempt's
candidate output. If the head or relevant base moves, old evidence stays
historical.

Pin the accepted pure policy source on this Draft for separate review and
take account of literal/input loading in any later candidate:

| Pure contract input | Examined Draft Git blob |
| --- | --- |
| `tools/nw08_check_fixture_policy.py` | `fd5037a5443bdbb45a7f53688def497b34557495` |
| `tools/nw08_developer_preflight.py` | `e34d11dd7dadb3029a359caba258a4a2913f8c92` |
| `tools/nw08_export_request.py` | `72b6ed683b4ed076cd2cf9a7e2c89b2abcbe87cb` |

The fixture-specific candidate source review must bind the exported test
function, blocking/no-IO controller boundary, approved neutral ownership
helpers and their transitive code, `conftest`, dependency and interpreter
inputs. Bind every literal/root or descendant recipe separately to its exact
source bytes and SHA-256, and bind the actual native command line
(pre-call UTF-16LE encoding and explicit application image), exact closed
environment block/CWD, and allowed roles from an independently expected
plan. The independent receiver derives the expected argv/environment
digest from that private, reviewed exact-input record before launch,
never by canonically hashing what the fixture later claims it used.
Compare UTF-16LE bytes before the mutable CreateProcessW call (including
the specified NUL separators and final terminators), not argv reconstructed
from stdout. The child receives only an independently admitted absolute
`python.exe`, fixed `-I -S -B -c` and the one reviewed literal, never a
file input, graph, shell, compiler, PATH result or arbitrary argv.
Child/descendant use memory and their admitted pipes only: no file creation,
read of project inputs, socket/service, cache/temp write or separate
fixture result file. Normal CPython runtime loads and parent stock CI
artifacts are not child-created project output. Bind the actual image,
adjacent Python DLL, relevant Windows trusted-system dependencies,
exact stdlib/extension/import closure (including `_ctypes` for the later
adapter) and link-time/loader identities; reconcile `._pth`, `pyvenv.cfg`,
startup ZIP, registry inputs and search behavior per the approved design.
Require stable admitted full-install provenance in the actual owner context,
verified closure and no alternate launcher, writable view or inherited
startup override. A hash of a filename, base repository or self-report alone
cannot stand for loaded bytes. Only publish sanitized role aliases, approved
source/recipe IDs and digests; physical paths/env values stay private.

**Safe next proof before implementation release.** Independently identify an
already provisioned candidate against authenticated upstream release/package
provenance and a reviewed exact Windows image/installation receipt:
patch, x64 machine, original distribution digest, installed executable/DLL
and ordered import/extension and startup-configuration inventory, matched
to the actual owner/loaded profile and qualified neutral CWD. Use only
read-only repository/public provenance and an existing authenticated
host inventory or a separately reviewed future **non-launching, read-only**
inspection on an eligible existing host. No download/install/activation
as a substitute, and no dispatch to discover these inputs. If the currently
available stock lane cannot satisfy that evidence and its own separate
setup authorization, keep HOLD; then propose only the specific missing
receipt or admission predicate. No new registry allowance.

## 3. Fixed lifecycle and containment

Parent checks raw `FOCUSED_TESTS_JSON` against the frozen singleton **before
any fixture work**, and the selected pytest node identity exactly. Generic
prefix/subtree allowance in [stock audit](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/ci/development.py#L76-L185)
is not sufficient here. Verify existing exact Actions identity, checkout
tree and current invocation from trusted same-attempt data:
repository/PR/base/head/ref, dispatch event, run and attempt and expected
Step mode. Refuse a copied, different, duplicate or missing input with a
nonpassing selected test, never `skip`. Receiver checks the same
conditions against the service's record, not environment values forwarded
to the children. Execute no fixture from startup, local collection, an
unrelated selector, a test-only env spoof or stale context.

The future launcher maps real acquired facts to the reviewed pure arm model.
Use the approved private Job with **create-time JOB_LIST**, separate
handle-list/suspended primary thread, verified held image/token/Job witness
before its sole resume, no launch-then-assign or nested-job fallback;
failure is an explicit refusal. Verify the exact retained startup copies,
parent readers, process/thread roles, kill-on-close and membership;
descendant fixture uses only its fixed recipe and the eligible creation-time
inheritance rule. Output is bounded in memory by **512 bytes per stream**;
controller observes the first over-cap count without retaining the excess.
No unbounded terminal forwarding or raw banners. The full fixed roster is
`positive`, `cancel_before_resume`, `owned_descendant_cancel`, `output_bound` in
that order. At most one private job per arm is live. Use the approved 45 s
single parent envelope, at most 6 s work and 4 s retirement per arm,
retirement no later than the earliest fault plus reserve and never beyond
the unchanged hard/parent boundaries. Finite cancel literals cannot
naturally retire until at least 20 s from startup, later than any arm proof
window. If remaining outer job time cannot afford the whole envelope and
the generic test/receipt teardown, refuse; an outer GitHub timeout, cache
or clock reset cannot grant more work. This deliberately serial first
mechanism fixture does not claim a throughput limit for the production
worker, and its two independent pipe reads remain concurrent.

Before reporting expected cancellation, require both exact held live
identities at the applicable gate, verified owned Job termination and the
reserved exit on each signaled held process. No cancellation-arm EOF until
admitted termination; other running EOF-before-wait remains valid. Check
independent zero members, both EOFs, pump retirement and exact close roster
within the recorded boundaries. Retain first fault separately from
secondary cleanup/unconfirmed retirement. If any creation, syscall,
retirement, reader or close cannot be proved within the bound, no next
arm or success receipt. Quarantine in-memory custody; use only owned
termination and no filesystem cleanup on timeout. Time bounds cannot
guarantee cancellation of an in-flight kernel call. A closed job, claimed
version banner, marker, or click on Cancel is not evidence of retirement.
There is no intentionally escaped process negative.

## 4. One attempt, one log frame, independent receive

Do **not** add a fixture-controlled filesystem writer. The candidate's owner
may emit exactly one sanitized, bounded, canonical frame in stdout of the
exact selected PowerShell execution step with a fixed version prefix
`NW58_CHECK_MECHANISM_V1:`. On success include the exact attempt/source
record and frozen recipe/input IDs, all four ordered bounded event traces,
the independently keyed observed role aliases, clock and cutoff samples,
stream counts and only the prescribed fixed non-sensitive marker data.
No raw endpoint handles/PIDs, system account/profile, full paths, env,
unknown output strings, or arbitrary error text. Canonical JSON in UTF-8
with explicit version, strict UTF-8, no duplicate or unknown keys, floats
or implicit boolean numeric aliases, encoded as one unbroken base64 line;
limit decoded bytes to **24 KiB**, at most the pure model's **64 events per
arm**, and preserve the measured timeout and independent retirement
observations. The frame signature is not asserted; its identity comes
from the reviewed producer and service-bound attempt below, and its digest
binds the exact received bytes. Report bounded typed failure/retirement
status without an accepted frame when a required arm is missing, partial,
failed or unconfirmed. The existing generic artifact's selected-test
`focused-receipt.json` is a separate outer audit, not the custom receipt.

A later independent, read-only receiver is owned outside the candidate job
by the coordinator/independent verifier, using independently audited
receiver source rather than executing anything fetched from an artifact,
log, or candidate bootstrap. A temporary reference implementation, if
approved, belongs under `tools/ci/pr_focused/` or `tests/pr_focused/`
and is not part of the approved stock dispatcher. No credentials are sent
to the fixture. Require:

1. Trusted Actions API evidence for the separately frozen current source,
   branch/base/PR and exact `workflow_dispatch` run **and attempt**. Use
   [attempt and log routes](https://docs.github.com/en/rest/actions/workflow-runs)
   and [exact-attempt job/step metadata](https://docs.github.com/en/rest/actions/workflow-jobs).
   Verify the single selected Windows job, expected `native-serial` step,
   authenticated workflow revision and successful allowlisted setup,
   execution and artifact publication stages. Reject native-serial authority
   reconstructed from child logs, impersonated setup, skipped selected work,
   an attempt replacement, unsupported runner or an expired/truncated log.
2. The original same-attempt stock artifact
   `focused-tests-294-<source>-<attempt>` via its exact workflow-run artifact
   ID/name, byte length, unchanged archive and service-provided archive SHA-256
   verified against the exact received compressed ZIP bytes. Never choose
   the most recent similarly named artifact. Use [GitHub artifact metadata](https://docs.github.com/en/rest/actions/artifacts),
   not just a public run URL. Require exact archive inventory for this
   native-serial proof (one ordinary `focused-receipt.json`; no custom
   evidence, isolated worker audit, hidden or extra files); strict JSON
   duplicate/type/size checks and no unsafe extraction. Require exact
   attempt/source/ref/tree/base/repository/PR in the receipt and the frozen
   exact one requested node, exact one collected node, successful setup,
   call and teardown, no collection skips or selection failure, exit 0.
   If original artifact bytes or full logs are not accessible through an
   authorized receiver, fail to qualify rather than taking a summary.
3. Exactly one complete encoded frame from the corresponding original step
   in that identified attempt's logs. Hash exact received frame bytes
   privately along with the original audit archive. Validate canonical
   decoding, closed schema and strict size/role roster, compare all
   expected source/runtime/recipe identities to the pre-dispatch record, and
   replay all four ordered arms with the exact reviewed pure policy.
   Build one fresh opaque ticket per arm. Reconstruct each event by
   its bounded ordinal and sample reference, attaching held-live evidence
   to that exact gate sample object, not a copied equal tick or earlier
   ticket. Reject
   role aliases/substitutions, parameter/exit/missing EOF/time/close changes
   or unresolved first faults. Do not import code from the received data.
   Link the exact run/attempt/job/artifact and digests in the PR only after
   all checks. This is independent reception and replay of a reviewed
   native observer's **record**, not cryptographic hardware or OS
   attestation and not a substitute for reviewing that observer.

Use portable fabricated negatives before native code: invalid/multiple
dispatch selectors, source/base/ref/event/run/attempt mismatches, truncated
or duplicate frame, archive hash/extra or case-aliased member, host token
and startup-closure substitutions, missing/open handle and prematurely
exiting writer, altered marker timing and forged complete summary lacking
expected per-arm facts. Independently demonstrated no false promotion
is required before considering a native selector eligible.

## 5. Disposition

At this revision classify **DESIGN / HOLD**. After the missing evidence is
resolved, exact native owner/source and receiver implementation and selection
must be separately reviewed, the immutable candidate bound to that review,
then a separately authorized Windows dispatch may be considered. No direct
repro command, native tool, selected developer compiler invocation, fixture
creation or runtime work is authorized. A later result would be
**administrative hosted process-mechanism only**, not a standard-account/
NUC eligibility check, Package/NW-57 evidence, user test, a production EXE or
acceptance, and not an argument to resurrect the withdrawn path control.

After any authorized focused proof, remove all disposable selector, helper,
receiver and configuration paths from the final candidate. Retain the
durable portable pure regressions, linked original evidence and independent
reviews. Verify cleanup in the exact prospective merge tree; obtain fresh
applicable final-head review and exact synthetic-merge CI under the unchanged
[engineering process](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/docs/engineering-process.md). A historical
focused attempt and doc revision cannot become final qualification, Ready
authorization or a merge decision.
