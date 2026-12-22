# NW-58: supervised local Windows EXE Check observations

**Proposed High-risk design increment (revision 2) for [#277](https://github.com/Bateriusz/nodewerk/issues/277), not implementation readiness.** Addresses the [scoped findings](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7753408065) on `7eb8e139da5ea7a53620d8ae7440710430dc14ee`. Grounded in current main `22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3` and the [scoped pure Check acceptance](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7753286958) at Draft `fb99a28e3ab7972665831ab1d8b78f1cbf01b2e6`. This extends [developer EXE preflight §2–3](developer-exe-preflight.md), not its separate configure/build gate. First native proof, if later accepted and authorized, is **one neutral process-mechanism fixture**. No actual compiler probe, stock production export, synthetic user export, or Windows run is approved by this proposal.

## 1. Scope and existing authority

An explicit local developer **Check** may eventually determine whether reviewed,
previously provisioned tools are the ones this request would use. Do not start it
when Studio opens, a graph opens, EXE is selected, or configuration is viewed.
No browser/environment/checkout-supplied executable arguments; no installation,
activation, access change, network retrieval, shell, script discovery, configure,
compiler input, package/EXE creation, digest-helper creation or execution,
project/template change, or destination path operation. **Package is independent**
and neither waits for nor launches this developer Check. Admission of editable
source, temporary filesystem custody and destination publication remain separate.
The [withdrawn pathname fixture HOLD](https://github.com/Bateriusz/nodewerk/pull/294#issuecomment-7751538823)
is unchanged; this fixture neither uses that harness nor creates its replacement.

| Existing source | Keep / do not reuse as authority |
| --- | --- |
| [NW-01 supported installation/input assertions](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/Nw01.Windows.psm1#L548-L680), [manifest](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/benchmarks/toolchain-manifest.v1.json#L4-L55), [provisioning sources](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/toolchain-sources.json), [DXC version aliases](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/tool-version-identities.json) | Keep exact selected registered MSVC `Hostx64/x64` ownership, versioned SDK/UCRT, first-match RC and include/lib contract, plus explicit MT and AR from R2.1. NW-01's [PowerShell banner helpers](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw01/Nw01.Windows.psm1#L199-L255) invoke paths directly and are not our supervisor. Do not run installer discovery, `vswhere`, shell imports or `vcvars` from Check. A missing independently attested installation selection can remain unverified. |
| [NW-02 active tools and banners](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1735-L1817), [private helper build](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1819-L1848), [golden verification and native digest](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1932-L2005) | Keep the x64 active inputs and exact bounded banner recipes described below. Keep the helper and golden protocol for later **explicit** EXE preparation; its shared/hosted/test override selectors, cache, source hashing shortcuts and direct subprocesses are not Check authority. Check neither calls the helper resolver nor creates objects, an EXE or a golden input. |
| [Hosted job and gate](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L25-L65), [first-fault and gate order](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L92-L143), [cleanup and result](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L496-L566) | Reuse the neutral bounded-envelope, first-causal-fault and job/pipe retirement algorithms and tests by extracting a narrow policy-injected seam, **not** by calling hosted `run_command` or copying a second scheduler. Its Python bootstrap must execute trusted interpreter startup before job assignment; its inner target and environment are generic. Its `_Output` tail plus callback is not complete parseable output custody. Use distinct local child/capture and policy injection below, preserving hosted callers' behavior. |
| [Hosted command wrapper](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L164-L185) and [exceptions](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L270-L298), [MSVC exit rule](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/bounded_build.py#L372-L399), [runner budget](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/ci/runner_budget.py#L198-L245) | Neither `GITHUB_ACTIONS`, CI owner/attempt variables, `NW_CI_*`, environment defaults, hosted MSVC idle helpers nor `OwnedBuilds.call` mint local authority. No synthesized hosted context, no process termination by image name, no shared caches or actions. Local Check must handle its own exact LINK recipe and retire all descendants without the hosted helper exception. Read hosted controls as evidence for those controls only. |
| [Studio preview worker](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw08_gui.py#L106-L249), [Configure Export mutation](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw08_studio.py#L550-L595), [legacy DXC launch](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L3760-L3851) | Reuse the division between an owned worker and owner-thread generation/cancellation decisions conceptually. Do **not** reuse PreviewDispatcher's daemon or hosted context joining as a lifetime guarantee, nor call legacy configure/export/preview from Check. No GUI/menu wiring or NW-57/#241 change here. A later adapter must retire the Check across graph replacement, not infer retirement from an idle/stale widget. |

## 2. Narrow production observation proposal (not the first fixture)

1. **Capture once, attest before executing.** Extend the pure Check ticket
   with a future owner-issued launch record, not another ambient token:
   exact action/session/generation, selected checkout/pin version, activated
   registered x64 installation, sanitized captured environment, eligible member
   file identity plus immutable digest, loader closure, work cutoffs and each
   allowed recipe ID. Use the actual primary-token owner below for all
   environment and origin checks. Reject malformed or duplicate case-folded environment keys
   and unresolved, relative, empty or foreign search components when they can
   affect first match. Resolve observed first-match paths as evidence only, then
   compare against independently admitted installed members; do not invoke a
   search result until ownership and architecture match. A PortableGit first
   `link.exe` fails without probing it or searching past it. Accept a reported
   exact version only in combination with independently verified install or
   archive-member custody. Lack of independent provenance is
   `unverified_identity`, not “missing” or permission to fall back.
2. **Do not trust an absolute EXE name alone.** Bind the tool image, its
   loading context and applicable non-system DLLs (explicit DXC trio,
   admitted tool-local support and runtime closure); trust the documented OS
   loader/known system dependencies only on the supported Windows host.
   Inspect both image and effective search inputs under the admitted custody
   domain, not the current user's working directory, repository, TEMP, `PATH`
   or Py launcher. Reject unexpected loader-affecting state (including
   inherited adjusted DLL search semantics if not demonstrably reset in the
   authorized process), unsupported topology, aliases, untrusted current
   directory, user plugin/response/init inputs, and any unresolved dependency.
   See Microsoft's [CreateProcessW](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)
   and [DLL search order](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-search-order).
   An identity sample does not make path-based process creation atomic; require
   independently admitted existing local installation and working directory
   custody stable against the ordinary caller and other untrusted writers
   for the operation, recheck immediately before invocation and withhold the
   result on post-observation drift. If custody, loader closure or the supported
   host layout cannot be established, stop before launch. A hostile admin,
   replaced installation or unsupported loader configuration is not contained
   by a Job Object. Do not create a working directory under an unverified root.
3. **Closed, observation-only plan.** Native command selection is a reviewed
   enum and an internal literal argv template beyond the single admitted
   application image. No caller/graph/workflow can provide argv, a script,
   an env override, a directory or an executable. Use only a minimal
   reviewed case-insensitive child environment built without mutating
   `os.environ`: required OS/activation inputs and controlled working root,
   no `CL`/`_CL_`, `LINK`/`_LINK_`, Python hooks, CMake project/toolchain
   and package hooks, hosted/test digest selectors or CI identity. Check
   the complete effective launch environment as evidence; strip unneeded
   settings and refuse if a needed one contradicts activation or custody.

| Proposed recipe after separate real-tool qualification | Exact admission / result |
| --- | --- |
| `CL_HELP`: admitted x64 `cl.exe /HELP` | Allow exit 0 only, require the exact MSVC numeric token from the verified checkout pin. No filename, compiler input or injected flags. |
| `LINK_HELP`: admitted x64 `link.exe /?` | Allow 0 or documented stock-probe 1100 only for this exact recipe with the stock pinned `Incremental Linker Version` banner predicate and exact token. This is the existing repository's [observed bounded LINK contract](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L1800-L1817), not a general Win32 exit rule; an unsupported localization must fail closed until qualified. |
| `CMAKE_VERSION`, `NINJA_VERSION`, `DXC_VERSION`: admitted absolute images with literal `--version` | Exit 0, complete bounded output, exact existing pinned identity including DXC's known full report identity and both DLL bindings. No configure/preset invocation, file or shader inputs. |
| SDK/RC/MT/AR, module/data trees, SDK include/lib search and other Check members | Metadata and custody only; **no** execution. A banner cannot establish ownership, effective compile/search order or compatibility of a later configure. |

Do not use a raw tail as a parser input. Use separate bounded stdout/stderr
capture with fixed storage and byte counters, preserve only sanitized phase
and outcome outside the owner, and fail if either stream overruns, never
reaches EOF, or has invalid expected fields. Reject malformed/duplicate or
contradictory exact version evidence, rather than recognizing a prefix alone.
Real tool/locale-specific byte bounds and parser acceptance need a later
evidence-based review; the neutral fixture's tiny bounds are not production
defaults. A partial selection is never reported as all Check members proven.
Independent read-only facts can be collected once and reused; only recipes
whose entire admission closure is complete may be launched. A single neutral
fixture exercises one owned job at a time; production scheduling and any
parallel version arms remain separate work with a shared owner deadline and
independent child/pipes.

## 3. Native owner, custody, and monotonic handoff

- **Admit the actual process owner.** The Win32
  [CreateProcessW contract](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)
  uses the calling process's primary token, not an impersonating worker's
  effective token. Open the private launch owner's primary token with
  query-only access and verify the expected interactive user's account
  and logon/session identity, integrity/elevation, groups and relevant
  privileges against an independently known standard-account session.
  Do not admit elevated or split-token administrators (even filtered),
  service/managed-system accounts, AppContainer or unrecognized token
  profiles to this first ordinary-user route. Require the actual launch
  thread to be non-impersonating; only the documented `ERROR_NO_TOKEN`
  result is evidence of absence, not access denied or unknown. Bind the identity
  and group/privilege evidence to the already loaded trusted user profile
  associated with that primary token, plus the install, CWD and loader
  authority evaluated for that identity. `USERPROFILE`, `PATH` and a
  same-name Windows account do not attest it. Recheck the process/thread
  predicates immediately before CreateProcess and the held child's
  effective primary-token identity/class before resume (not equality of
  opaque token object IDs). No token switching, impersonation, launch-as,
  loading/resetting user profiles, ACL/registry/policy change or
  privilege elevation. Any unresolved mismatch is an explicit refusal.
  See [OpenThreadToken](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-openthreadtoken),
  [token information](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-token_information_class)
  and [GetUserProfileDirectoryW](https://learn.microsoft.com/en-us/windows/win32/api/userenv/nf-userenv-getuserprofiledirectoryw).
  The neutral hosted administrative mechanism lane binds its **actual**
  administrator authority separately and never exercises an ordinary-user
  success branch.
- **No creation-to-ownership gap.** Configure an unnamed, private,
  noninheritable, kill-on-close Job first, and hold it independently of
  the worker's in-flight call. Require the platform's supported
  [`PROC_THREAD_ATTRIBUTE_JOB_LIST`](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute)
  with this exact Job supplied in `STARTUPINFOEX` at suspended
  `CreateProcessW` time, alongside the explicit handle list. Keep the
  attribute backing storage and referenced handles alive through the
  documented attribute-list lifetime; no implicit launch route. Microsoft
  lists support starting with Windows 10 and Server 2016, but an
  OS version string does not prove support in this owner's actual job
  hierarchy. Refuse missing/failed attributes, a failed suspended create,
  or incompatible/unverified nesting or membership; no bare CreateProcess,
  launch-then-assign, breakaway, hosted gate bootstrap or unowned retry.
  Do not assume a never-resumed child can time itself out. Closing this
  private Job is an abnormal shutdown backstop, not positive retirement
  evidence. Keep the Job and launch receipt in owner custody throughout
  creation; if the kernel call is late or its outcome is ambiguous, keep
  that Job quarantined, with no second launch and no assumed-safe cleanup.
  See [Nested Jobs](https://learn.microsoft.com/en-us/windows/win32/procthread/nested-jobs).
- **One release, exact handle and image.** Use explicit `lpApplicationName`,
  literal correctly encoded argv/Unicode env, controlled existing CWD, no
  shell/no console. Only valid EOF stdin and stdout/stderr child endpoints
  may be inheritable in the exact attribute handle list; Job, process,
  thread, tool authority and other pipe ends are not. The allowlist does
  not protect against a concurrent inherit-all launcher in the same process;
  require a private launch owner with no such concurrent path, and close
  the owner's copies of child endpoints promptly. Keep exact process and
  primary thread handles returned by creation. Record suspended creation and
  absence of release in the owner's ledger, not as an inferred process state
  or a reason to run untrusted code. Before the sole resume, verify this
  held instance is live, is in the exact Job, and has the admitted image
  identity and primary-token class; compare the held process image with
  pre-admitted stable path/image evidence, not a basename, bare PID or an unavailable hash. Order resume
  under the same gate as cancellation, work timeout, owner replacement and
  first fault. On a returned handle with failed verification, never resume;
  use only the retained instance/private Job for cleanup and withhold the
  receipt until retirement is independently observed. No handle or image
  verification fallback. Trusted image/loader custody is required **before**
  process creation, not merely before resume.
- **One envelope, two independent predicates.** Bind one monotonic integer
  clock domain and immutable owner work and hard retirement boundaries to
  the pure ticket. Sample at request handoff, before any admission/release,
  after observation/retirement and at continuation; no extension, no
  ambient wall clock, no old callback clock injected into a replacement.
  Parallel drains use a fixed-size local buffer and no caller sink or
  UI callback. A reader latches overflow and discards subsequent bytes during
  bounded retirement; no output forwarding or unbounded buffer is introduced.
  Owner-visible failure/status stops waiting at the cutoffs, but
  a blocking kernel call, hashing I/O or stuck read moving past the cutoff
  is not forcibly made safe by a timer. Keep the acquisition/launch worker
  owned off the caller thread; if terminal resource custody cannot be
  observed, publish no success, spawn no replacement, and retain the
  owner ledger for conservative retirement. No infinite wait in the caller,
  no path cleanup or file deletion on timeout.
- **Fault before cleanup, and cleanup is not a result.** Record the first
  authenticated fault/cancel/timeout under the same gate as admission.
  Terminate only owned private job members on failure; authenticate the
  process/thread state, drop their handles, witness zero active Job members
  within the original bound, observe **both** EOFs, join both pumps and
  verify all closes. A process exit code, terminate request, last-handle
  close or cancellation request alone is not evidence this happened.
  Microsoft documents [Job semantics](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects),
  [anonymous-pipe EOF](https://learn.microsoft.com/windows/win32/ipc/anonymous-pipe-operations)
  and [CancelSynchronousIo](https://learn.microsoft.com/en-us/windows/win32/FileIO/cancelsynchronousio-func);
  cancellation is a request, not completion. Do not close a pump-owned
  stream from another thread and assume the thread retired. Preserve
  timed-out/denied/foreign/cancelled as the first typed cause, record
  unconfirmed retirement independently, and prefer conservative HOLD if
  any owned handle or pump is unresolved. Retain the exact old ticket
  for a first diagnostic until retirement/replacement per the pure policy;
  neither turns into readiness. An affirmative result requires the
  effective member receipt from complete observations and confirmed
  retirement before the work cutoff; subsequent explicit EXE continuation
  independently checks current context/clock and fresh member identities.

## 4. One later neutral native mechanism fixture

No files created, no temp-home assumptions and no protected project data.
The [focused dispatcher](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/.github/workflows/pr-focused-tests.yml)
selects a Python **series**, not an exact interpreter digest. Require
authenticated preexisting local Windows x64 CPython 3.12 plus the exact
patch build, image identity, Python DLL, loader path, stdlib/extension
closure and independently admitted existing neutral CWD. The exact
provisioning receipt and fixture code identity must precede launch;
neither a banner, `sys.executable`, `RUNNER_TEMP` nor a process's
self-reported module path can originate that authority. If those predicates
are unavailable, report the fixture unavailable with a failing
qualification, not skip-as-pass. No download, installation, setting
changes, new account, file writes, reparse creation, Git invocation or
arbitrary subprocess command.

**Startup is an input.** Use only the admitted full-install
`python.exe` with literal `-I -S -B -c` and the fixed arm source.
Those flags are defense in depth, not code authority. In the first
route, require independently witnessed absence of executable-/DLL-relative
`._pth` overrides and executable-/parent-relative `pyvenv.cfg`, a
known exact stdlib landmark and the known, admitted startup ZIP or proven
absence at every applicable location. Bind the actual ordered stdlib
and extension lookup, including importable cached bytecode, loader
dependencies and any initialization imports. No user/site path, writable
search entry, fallback prefix, startup script, `import site`, launcher
shim or env injection. For registry-provided Python paths, prove
non-consumption for the verified exact distribution and isolated
initialization rather than relying on a version string or the absence
of `PYTHONPATH`: the upstream Windows [lookup notes](https://docs.python.org/3.12/using/windows.html#finding-modules)
describe registry and file-based inputs in general, while [CPython's
pinned source example](https://github.com/python/cpython/blob/v3.12.13/Modules/getpath.py)
guards Python registry paths with `use_environment`. Trace the
**actual** selected patch build, or refuse if registry/search, startup ZIP,
load order or any imported byte authority cannot be shown; don't edit or
relax the host's policy. See [the flag contract](https://docs.python.org/3.12/using/cmdline.html).
An independently observed foreign or unexpected startup input is a
pre-launch refusal, not something to test by running it.

**One exact in-Job descendant, only for the cancellation arm.** The
direct fixture child is created with the owner's explicit Job list.
The one descendant may be created only by that admitted fixed literal
through direct `CreateProcessW` from inside the verified Job, with
no breakaway, parent substitution, shell or alternate broker. This uses
documented [creation-time inheritance in Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects#managing-processes-in-jobs),
not a post-creation assignment. Require the eligible effective nested
hierarchy to preserve this exact private Job on that creation or do not
run the arm. Bind the descendant before launch to the **same admitted
absolute image, primary-token/profile class, startup/loader closure,
literal finite descendant argv, exact env, CWD and only the authorized
EOF stdin and same arm's stdout/stderr endpoints**. The parent literal
is the only in-job launch owner; no global inherit-all, reopened paths,
sibling pipe ends or inherited Job/authority handle. There is no third
process or arbitrary-broker claim. The negative for unsupported effective
nesting or unavailable retirement stays a portable fake-backend negative,
not an intentionally escaped real process.

| Exact arm in one disposable selector | Parent's independent outcome predicate |
| --- | --- |
| `positive` | Exact ASCII bytes `NW58-FIXTURE-OK\n` on stdout and `NW58-FIXTURE-ERR\n` on stderr, exit 0, exact image/membership/resume evidence, both pumps and all owned processes retired. |
| `cancel_before_resume` | After create-time Job admission and held-instance verification, owner latches Cancel before resume; no resume, no child sentinel, observed owned-job termination on its exact held process and both pipes retired. The controller event, not the child's lack of output alone, proves the gate was never opened. |
| `owned_descendant_cancel` | Exactly two fixed readiness records and two independently held, currently live, image-bound process instances in this exact Job under the actual known parent/descendant relationship **before** cancellation. Parent then observes its reserved Job termination exit code on both signaled instances, followed by equivalent zero-member, EOF and close proof. Markers, aggregate counts and a natural exit alone are not sufficient. |
| `output_bound` | Fixture writes fixed out-of-bound bytes, with a known small per-stream cap. Parent observes the overflow class as the first fault, never passes the output parser, and independently witnesses complete retirement. No fake success or receipt from a prefix. |

For the cancellation control, use candidate IDs from the private Job's
process list only to acquire real query/synchronize handles. Retain the
original child handle and the exact new process handle; independently
check live state, creation ordering, expected image, token identity,
and membership of each by its held handle. Check the descendant's
parent relation with the original child still live and held (the
documented [PROCESSENTRY32W](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/ns-tlhelp32-processentry32w)
snapshot supplies candidate parent evidence, not identity alone); recheck the
fixed roster before triggering cancellation. Refuse on missing/disagreeing
observations, early exit, inaccessible instance or extra members; never
target a PID from stdout. Neither role uses the reserved job-termination
exit code from inside its reviewed literal.

For the bounded cancellation proof, each running fixture literal's
earliest natural exit is no sooner than **20 s after its own startup** on
its monotonic timer (distinct fixed natural-exit codes), later than the
arm's absolute at-most-10 s work/retirement proof window. This finite
self-exit is a backstop only; it is not timeout cleanup or a declaration
that a suspended program can self-retire. With both instances live under
the same job, latch Cancel, request [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject)
on that private Job with a reserved fixture exit value, and get both
exact instances signaled and report that value using
[GetExitCodeProcess](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getexitcodeprocess).
Then close the process handles, verify Job occupancy is zero, both
pipes reached EOF and all handles/pumps retired by the immutable cutoff.
A premature, natural, wrong-code or unobservable exit is a failed
control even if the Job becomes empty. No intentionally orphaned
process, and no assertion about Job containment of arbitrary brokers.

Proposed fixture-only containment: one 45 s parent envelope, up to 6 s work
and 4 s retirement per arm, capped by the parent's unchanged work/hard
cutoffs. Two concurrent stream readers per owned arm with a 512-byte cap per
stream. This is a conservative proof boundary for a bounded fixed program,
not a performance target; actual phase and retire timing would decide any
future bounds. Exactly one arm may own a job at a time in this first fixture;
the next arm cannot run on unresolved retirement. Static roster and independent
negative checks are reusable, without repeating a tool build or adding a
workflow. Only after the parent verifies the complete fixed roster, image
authority and retirement does it emit one immutable sanitized summary in
the existing test output: exact repository revision/selector/attempt where
applicable, allowed recipe IDs and executable/fixture identities, status,
exit classification, sample/phase durations, stream byte counts/outcome,
retirement and first-fault codes. No child-authored “pass” envelope, raw
banners, environment values, account names, machine paths, PIDs, or custom
files to publish. Anything missing, drifted, skipped or unconfirmed cannot
qualify; report sanitized diagnostics without an accepted success summary.

Before a native fixture, portable fakes must cover no automatic launch,
wrong image/custody and forbidden recipe, environment and exit aliases,
an effective thread token mismatched to the process primary token
(including a standard-looking thread in an elevated process), service,
split-token and profile mismatches, unsupported create-time Job attributes
or nesting, wrong Job/image or resume failure, and deadline before release.
Reject injected foreign `._pth`, `pyvenv.cfg`, ZIP/registry/module inputs
and a descendant CWD/env/image/handle substitution before any launch.
Include incomplete/extra/replaced members, a natural-exit substitution
or unknown per-instance termination, separate stream partial/overflow,
zero members with missing EOF, unconfirmed closes, and supersession and
retirement in either order.
Use injected trusted facts for these tests; they are not Win32 qualification.

New local/focused launch-boundary code and its exact selector/receiver must
have independent DESIGN before implementation, then scoped CODE review and
explicit authorized exact-source selection before any Windows run. If a
hosted Windows control is subsequently approved, use only the generic
focused route on the exact Draft, current workload rules and conservative
native fallback; no workflow/registry change, spoofed hosted flags or
permission elevation. Hosted `windows-2025` is an **administrative
mechanism control**, not ordinary-user evidence or a real tool check. Treat
the reviewed provisioner and authorized hosted administration as trusted for
this control; a mutable arbitrary runner path or a role environment flag
cannot attest that trust. An actual clean standard account and ordinary
primary-token/profile qualification, real tools and source/destination
custody are separate future gates. No
owner test, personal evidence, product acceptance, production artifact,
integration or merge follows from this design.
