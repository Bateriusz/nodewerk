# NW-58: exact focused mechanism fixture and independent reception

**Proposed High-risk DESIGN revision 2; HOLD on implementation and Windows execution.**
Addresses [the scoped design findings](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7754009041).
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
before test execution. This is **not** a no-tool or no-install hosted job.
The stock prerequisites include actions/checkout, setup-python tool-cache
selection and its distribution-download fallback, validator/collection setup,
`python -m pip install -r ci/portable-pytest-requirements.txt`, classifier,
then the Windows composite's cache restoration, NW-01 provisioning fallback
(including MSVC/SDK/LLVM and portable tool pins when selected by the existing
route), activation and doctor. Generic test/receipt and artifact actions
also run. This inventory is not an assertion that every fallback would run
or has been approved. There is no compile, DLL/helper build, configuration/doctor invocation, compiler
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
closure, the independent receiver source revision, all expected input
identities and the approved bounds below. Label fixture-compiler output
**not applicable**: the only fixture executable image is the exact
approved pre-existing interpreter. Do not point this record at this design
SHA as though the future selector exists. Record later run/attempt/job IDs
from Actions into one immutable attempt instance. Never fill “expected”
values from candidate output. If the head or relevant base moves, old
evidence stays historical.

**The proposed no-new-input route has two different authorities.**

1. **Reviewed public source commitment.** Reserve one disposable data
   manifest, `ci/pr-focused/nw58-supervised-fixture.v1.json`, as part of
   the future exact candidate tree. It contains no routes or arbitrary
   execution text: fixed recipe IDs and literal digests, selector and
   caps, closed guarded-source digest roster (excluding the manifest's own
   bytes), expected exact CPython distribution/member and startup
   inventory digests, sanitized environment and CWD derivation rules,
   and the expected independently issued host authority receipt ID/digest.
   The coordinator's independently read Git snapshot and frozen PR record
   bind candidate head/tree **to** the exact manifest blob/digest; the
   manifest never tries to contain its own enclosing commit or digest.
   The parent reads the reviewed tracked manifest only from the
   authenticated exact stock checkout, verifies the approved fixed
   manifest derivation/closure and uses that immutable read once. The
   receiver independently reads the same manifest bytes by the frozen
   head/tree/blob from verified Git, not from the job's logs/archive. No
   extra dispatch field, custom GitHub variable, environment-provided
   path, external configuration fetch, writable source substitution, or
   separately injected file. The stock workflow supplies the checked
   `NW_CI_CONTEXT`, checkout/selector environment and generic receipt,
   not an independent installation attestation. If the parent cannot
   bind the loaded manifest and transitive bytes to the authenticated
   source through that route, this stays HOLD, not a trust shortcut.
2. **Independent private local authority before fixture work.** A reviewed
   pre-existing host provisioner receipt, or a separately authorized
   read-only attestation of the selected existing host, must account for the
   actual admitted owner/profile, immutable installation/loader/import
   closure and neutral directory custody under the manifest's fixed
   origin rules. The host-side consumer must be able to verify this
   authority independently of any candidate/child claim through a
   predetermined, documented existing trust source; verify it on that
   host against the reviewed public ID/digest before launch. The separately
   authenticated verifier receives the same authority provenance and
   expected commitment via that pre-work decision, not a replacement
   receipt from the test. The manifest carries only releasable digest and
   logical role commitments; absolute paths, raw Windows environment,
   actual account/profile and any protected receipt contents stay on the
   host and are neither inline inputs nor public artifacts/logs. A matching
   known package attests its member bytes, not the loaded host's runtime
   layout or CWD. If the stock lane cannot consume a matching independently
   issued local authority without a new input/install/policy/credential,
   it is unavailable. No such trusted binding is demonstrated on the
   currently inspected hosted route. Do not mint it from the test's own
   hash or a version/banner. No new receipt location or source becomes
   trusted merely because it appears in a proposed manifest.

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
environment block/CWD, and allowed roles under the reviewed manifest and
independently receipted private inputs. The host computes and checks exact
pre-call UTF-16LE command line, environment bytes and CWD (including the
specified NUL separators/terminators) against that private expected
record, not argv reconstructed from stdout. The receiver checks prebound
recipe bytes and sanitized role/environment/CWD commitments from the
independent authority; it need not see or derive a hash of an account,
path or raw environment. If it has no authentic independent commitment,
it refuses. The child receives only an independently admitted absolute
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

The selected parent checks genuine runner-supplied raw
`FOCUSED_TESTS_JSON` against the frozen singleton **before any fixture
work**, under the already-authenticated stock execution environment, and
checks the selected pytest node identity exactly. The receiver independently
proves only the exact **parsed** requested and collected singleton: the
stock `focused-receipt.json` contains the parsed lists, not the original
`inputs.tests` bytes. A parent's reported check is not independent
raw-byte evidence. An independent raw claim would require an authenticated
stock observation of the original input bound to the same attempt; none
is shown here and no such claim or new input is required. The parent
must fail if the actual raw runner value or its provenance cannot be
observed. Generic prefix/subtree allowance in [stock audit](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/ci/development.py#L76-L185)
is not sufficient here. Verify existing exact Actions identity, checkout
tree and current invocation from trusted same-attempt data:
repository/PR/base/head/ref, dispatch event, run and attempt and expected
Step mode. Refuse a copied, different, duplicate or missing input with a
nonpassing selected test, never `skip`. The receiver checks parsed
selection and source/identity conditions against service records, not
environment values forwarded to the children. Execute no fixture from
startup, local collection, an unrelated selector, an env spoof or stale context.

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
that order, under one admitted parent session and its one monotonic clock
and origin. Freeze one owner-side monotonic origin before the first arm
may acquire a Job, from the verified host observer's
[monotonic clock](https://docs.python.org/3.12/library/time.html#time.monotonic_ns).
Use integer milliseconds relative to that one origin; record actual
acquisition/observation samples in the owner, not child-supplied elapsed
times. Freeze the parent hard stop against that origin. Report all arm
samples in the same domain and use one strictly increasing event
ordinal sequence across arms, never a rebased per-arm clock. It remains a **45 s single parent envelope**,
at most 6 s work and 4 s retirement per arm, and retirement no later than
the earliest first fault plus reserve, the arm hard stop and the common
parent stop. Finite cancel literals cannot naturally retire until at
least 20 s after their respective startup, later than each arm's proof
window. If remaining outer job time cannot afford the whole envelope and
generic teardown, refuse; a job timeout, cache or clock reset cannot grant
more work. The initial fixture is deliberately serial between arms, with
two concurrent drains inside one arm, not a throughput target.

An accepted four-arm receipt includes a parent roster, not four independent
“passed” booleans: one owner/session receipt ID, one resolved clock origin and
fixed hard boundary, plus the exact expected arm order. Pin a distinct
private Job capability and distinct custody ledger/lease per arm, recording
the real fresh Job acquisition and per-arm deadline on the parent's clock.
The observer binds opaque identities to acquired object instances, not
just names, recyclable raw handle/PID numbers, or independently chosen
arm labels. A reused numeric handle after witnessed close is not object
identity; reuse of a previously admitted **custody or Job object** is a
failure. Record affirmative retirement and custody release (closed Job
ledger, exact process/thread and pipe roles, both EOFs and joined pumps)
from each arm before the next Job acquisition or any new CREATE. Enforce
strict event order and a later monotonic acquisition tick than the preceding
affirmative retirement tick; missing/overlapping evidence cannot qualify.
The final retirement remains in the same frozen parent window and precedes
the success frame. The independent receiver validates this outer roster
and all cross-arm chronology, per-arm deadline and uniqueness predicates
before replaying the four exact typed arm transcripts with the same
immutable owner bounds. Reset/reuse or reassigned clock evidence fails
even if all four arm replays pass separately.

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
observations. The frame is not a signature; its identity comes from the reviewed
producer and service-bound attempt below, and its digest binds the exact
received bytes. Report bounded typed failure/retirement
status without an accepted frame when a required arm is missing, partial,
failed or unconfirmed. The existing generic artifact's selected-test
`focused-receipt.json` is a separate outer audit, not the custom receipt.

A later independent, read-only receiver is owned outside the candidate job
by the coordinator/independent verifier, using independently audited
receiver source rather than executing anything fetched from an artifact,
log, or candidate bootstrap. A temporary reference implementation, if
approved, belongs under `tools/ci/pr_focused/` or `tests/pr_focused/`
and is not part of the approved stock dispatcher. No credentials are sent
to the fixture. **Freeze the following receiver-only containment limits
before allowing any retrieval**; these are rejection boundaries for a
small receipt, not measured service-speed targets or fixture time budgets.

| Receiver resource | Fixed admission and refusal boundary |
| --- | --- |
| Trusted metadata | Only the original service repo/run/attempt/job and artifact metadata for the recorded IDs, once each; at most 256 KiB per response and 1 MiB aggregate. Bounded parse with duplicate/type/key checks. If unambiguous identity needs further discovery, another page or another attempt, stop rather than search variants. |
| Stock artifact | Stream the single original compressed ZIP, at most 64 KiB compressed (including container metadata) and 64 KiB total expanded. Exactly one ordinary root file `focused-receipt.json`, max 64 KiB; no symlink/junction/alias, duplicate, path traversal, encrypted or unsupported archive member/read mode. Reject mismatched local/central ZIP metadata, CRC, recorded digest or trailing/unexpected data. Validate before trusting any expanded bytes, count both compressed and expanded data as read, and never extract to a path. |
| Original exact-attempt job log | Use the exact job selected by trusted attempt metadata, streaming its original job log, not a whole workflow archive or main/other attempt. Accept one identity-encoded log stream, bounded to 8 MiB received and scanned, retaining only a bounded line and the one permitted parent frame. Reject unsupported content encoding, truncated or unauthenticated step attribution, and duplicate frames. The selected frame must be an original line of the authorized selected step with a fixed prefix, not arbitrary console text that imitates step boundaries. If the available service form cannot attribute it adequately, HOLD. |
| Authorized parent frame | At most 32,768 encoded base64 bytes and 24 KiB decoded as defined above. Scan lines in bounded increments, never retain more than 36 KiB including framing; unrelated overlong lines may be drained without materializing them, inside the total log cap, but an overlong candidate frame is refusal. Canonical strict decoding and closed counts precede event allocation/replay. Don't use an unchecked decompression or nested attachment from the frame. |
| Clock, memory and scratch | One monotonic receiver envelope: 5 s admission, up to 30 s transfer (independent bounded original artifact and job-log streams may overlap after service identity is pinned), up to 10 s parse/replay, with a 5 s close/retirement reserve. Cap work by one 45 s absolute work stop, all resources by its 50 s hard stop and by first failure plus the reserve where earlier. Keep transient application buffers under 2 MiB, not an OS-RSS claim. **No temporary files, spools, extraction root or shared scratch**; if available access requires disk, an unbounded API materialization or a connector preview, HOLD instead of replacing the path. |
| After first fault | Stop admitting or reading additional bodies. Close/cancel the exact owned HTTP streams/parser and confirm retirement within the unchanged bound; late close, partial transfer, missing artifact/log/frame, failure to cap/cancel or unverifiable digest/root/authority is noncertifying. Do not retry, substitute a later attempt, retrieve any other log/archive/URL, guess a missing line, or accept a second response. Only the service's expected one authenticated HTTPS redirect per selected original blob is allowed; no forwarding access credentials to redirect targets. |

No guessed response length, source path, receiver behavior, runtime or
approval supplies a missing cap or trusted input. A safe, reviewed
receiver implementation and appropriately read-only service access must
exist before execution. Require:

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
   validate the shared parent roster and single 45 s timeline described
   above, including distinct actual custody roles and prior affirmative
   retirement before the next Job acquisition or CREATE. Then replay the
   four ordered arms with the exact reviewed pure policy. Build one
   fresh opaque ticket per arm referring to the same authenticated parent
   envelope; reconstruct by the bounded parent ordinal and sample reference,
   attaching held-live evidence to that exact gate sample, not a copied
   equal tick, reset origin or earlier ticket. Reject
   role aliases/substitutions, parameter/exit/missing EOF/time/close changes
   or unresolved first faults. Do not import code from the received data.
   Link the exact run/attempt/job/artifact and digests in the PR only after
   all checks. This is independent reception and replay of a reviewed
   native observer's **record**, not cryptographic hardware or OS
   attestation and not a substitute for reviewing that observer.

Use portable fabricated negatives before native code: invalid/multiple
dispatch selectors, stock parsed-selection plus mismatched parent raw
observation without inventing independent raw proof, source/manifest/blob/
base/ref/event/run/attempt mismatches, candidate self-attestation, and host
token/profile/startup/CWD/environment substitutions. Validate bounded
receive failures for wrong digest, extra/case-aliased/oversize ZIP members,
decompression overflow, oversized/truncated/duplicate frame, log cutoff,
partial streams and unconfirmed receiver close without retries. Exercise
reordered or overlapping arms, reused Job/custody capabilities despite new
labels, reset or mismatched parent window and next CREATE before prior
retirement, even when the separate arm replays could pass. Preserve the
already reviewed missing/open handle, premature writer exit and altered
marker timing controls. A claimed complete summary without the original
evidence remains noncertifying.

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
