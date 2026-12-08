# NW-40 historical and architectural audit

> **Historical findings, not project policy.** Normative requirements are in
> the [engineering process](engineering-process.md), accessible from
> [AGENTS.md](../AGENTS.md). The evidence below retains the original cutoff.

## Audit boundary

Audited [main `cbc971aa7363426fb5ddfc589a51e4d1601b10f3`](https://github.com/Bateriusz/nodewerk/commit/cbc971aa7363426fb5ddfc589a51e4d1601b10f3),
tree `699dcaffc263db7b27795da471a78dc658a4afcd`. Public repository
evidence cutoff: **2026-12-06 16:01:48 UTC**. The [inventory](engineering-inventory.md)
separates issue disposition, PR head/integration, hosted runs, published
model verdicts, archives and physical/owner observations. Changed PRs, CI
conclusions or acceptances after the cutoff are deliberately not our evidence.
Open PRs were read as separate historical branches, not as code on pinned main.

Method: enumerate every numbered public item through [#108](https://github.com/Bateriusz/nodewerk/issues/108);
join public PR metadata and Actions exact-head history to actual first-parent
Git integration; inspect dated public review/checkpoint records,
selected failed jobs and immutable artifact metadata, and spot-check
release, media, wire and validation consumers in the pinned tree.
This is a full task inventory and a material-evidence audit, not a replay of
every run or a line-by-line re-review of every historical change. Public
claims from an operator or reviewer remain attributed. Closing an issue or
finding a green exact-head run does not authenticate a private capture.

Selected archive checks performed for this audit: verified the four outer
ZIP digests, checked the sealed inner receipts against Git blobs and actual
PE/NWP/score identities for Barbarella R4 (28 inputs), the rejected Horse R5
producer (38), and the NW-39 Transit/Media fixture pair (6 and 7). The R5
bundle's internal consistency does **not** make its re-lowered scene valid;
the independent hosted job is the authority on that failure. Read the
actual NW-36 R10 native report: 12 exact sample cases, nine bloom integer
cases and a 16-frame soak are recorded; the 49-tap predecessor is exact
opaque zero and the adjacent normal case retains signed minimum-normal
bits. This audit inspected the result, not a new native execution.

Exclusions: the private archive and reference recordings, unreleased/unsaved
checks, personally identifying logs, expired/unavailable downloads, unobserved
hardware, and external projects or release candidates not in the public record
at cutoff. The user-provided material is not re-published. Timing labels and
qualitative judgments are not retroactively made comparable. If a link no
longer yields bytes, preserve the identity and the published disposition, not
a fresh verification claim.

## What the repository already gets right

- Versioned **typed graph → offline compiler/package → shared runtime** is
  a useful durable split. Product code and shared tools have functional
  owners even when historical file names have task numbers.
- [ADR 0009](architecture/0009-validation-and-evidence-lifecycle.md) already
  separates correctness, parity, performance and evidence identity.
  NW-01B's pinned proof and NW-14A's independent verdict are useful
  fail-closed controls, not bureaucracy to remove. [NW-11’s bounded owner
  decision](engineering-playbook.md#g--a-missing-hardware-report-may-be-an-unverified-residual-not-a-pass)
  changed the milestone’s acceptance condition without converting missing
  measurements into success.
- The [editable sample lane](ci/editable-release-samples.md) exposes errors
  other checks cannot: exact merged-plan vs compiled-head roles, independent
  re-lowering, closure, native assets and monotonic transport. In NW-30
  it rejected a runnable archive that two source reviewers had approved.
  That fail-closed detection is a **strength**, even though discovering it
  only after producing a full sample was costly.
- The NW-14 and NW-23 decisions keep the Common path when optional DXR is
  not a measured improvement. NW-22 keeps a preferred soundtrack despite
  technical approval of an alternate. These are valid bounded outcomes.
- The scoped, exact-head public author/reviewer receipts appearing in newer
  PRs are good practice. They are particularly useful when a numerical
  finding is based on emitted code and a CPU witness rather than an observed
  hardware failure.

## Architecture reconciled with evidence

| Boundary | Authoritative contract and actual consumer checked | Audit implication |
| --- | --- | --- |
| Product roles and graphs | [ADR 0001](architecture/0001-three-product-architecture.md), [ADR 0006](architecture/0006-nw02-typed-graph-semantics.md), [graph grammar](nwgraph-format-v1.md); [Studio save](../tools/nw08_editor.py), [peer composition reader](../tools/nw20_composition.py), [CLI](../tools/nodewerkc.py). | A saved ordinary child graph or an explicitly legacy peer is authoritative, not a sibling discovery convention or a stale regenerated JSON spec. Early roadmap references to a future editor are historical; [NW-08](nw08-studio-authoring-editor.md) describes the shipped editing route. |
| Lowering and wire | [Whole-film export](whole-film-export.md), [package ABI](nwp-format-v1.md), [scene packing](../tools/film_scene_table.py), [portable transform derivation](../tools/film_wire_transform.py), [Python decoder](../tools/nwp_package.py) and [C++ reader](../src/package/nwp_format.cpp). | Distinguish authored values, host arithmetic, intended wire bytes, and what readers/shaders consume. Existing qualified historical packages are tied to their old path. A field need not be active to break exact bytes. |
| Render and capabilities | [Common baseline](architecture/0002-platform-and-d3d12-baseline.md), [ordinary film admission](../tools/nw13_film.py), [opt-in inline DXR](film-inline-dxr.md), [optional DLSS/DLAA](nw17-reconstruction.md), [bounded media](bounded-film-media.md). | Preserve Common feature-level/profile requirements; optional work has separate evidence, binding and compatibility decisions. Engine support does not certify performance, an arbitrary operator combination or final art. |
| Temporal state and audio | [Temporal-state contract](architecture/0008-nw09-temporal-state.md), [procedural audio](procedural-audio-cube-b.md), [native decoder](../src/audio/procedural_audio.cpp), [physical cue policy](physical-audio-cues.md). | Local visual action time may slow, reverse or freeze without changing the continuous output sample clock. An exact native score, offline render or a zero underrun counter is not measured A/V or owner listening. |
| CI, ownership and delivery | [CI contract](ci/design-contract.md), [plan](../tools/ci/product_plan.py), [impact catalog](../ci/impact-map.v1.json), [portable auditor](../tools/ci/portable_tests.py), [delivery verifier](../tools/ci/release_sample_delivery.py). | The independent verifier authenticates input, receipts, sealed archives and re-lowered native scenes. Full collection must have one test owner. A green plan, Windows producer, source review or a named artifact alone is not the independent final result. |
| Physical and artist-facing evidence | [Playbook](physical-validation-playbook.md), [ADR 0009](architecture/0009-validation-and-evidence-lifecycle.md), [measurement protocol](scalability/measurement-protocol.md). | Physical adapter/presentation, offline transport, managed-resource counts and artistic or listening acceptance answer different questions. Do not copy artifact-specific targets to new films or scale claims. |

Existing automation enforces many input, graph, package, plan, test ownership
and archive invariants; no workflow can infer independent judgment, owner
intent, an untested device, aesthetic acceptance, or the causal scope of a
failure from a green flag. The engineering process should cover those
decisions while delegating procedures to existing authoritative documents.

## Findings and controls

Severity here describes outcome if the pattern recurs (High / Moderate / Low);
likelihood is a qualitative assessment of observed recurrence, not a
statistical estimate. **Now** means relevant to current delivery/claim, not an
instruction to open new work. **Next** means adopt in the next matching task.
**Monitor** means record, not mandate engineering effort. Each control maps to
an accountable step in the [engineering process](engineering-process.md#lifecycle-and-exit-evidence).

| ID | Type; severity / likelihood / reach / urgency | Observed mechanism and gap | Related engineering control and check |
| --- | --- | --- | --- |
| F01 | Systemic; High / repeated / platform and release / Next | An exact hardware SKU was used as compatibility criterion, blocking an otherwise relevant Ada board. [NW-01A](https://github.com/Bateriusz/nodewerk/issues/15) realigned capability policy; [NW-01B](https://github.com/Bateriusz/nodewerk/issues/16) separated and automated deployment evidence. Historical compact/feature tests still legitimately pin named measurements. The original decomposition didn't separate eligibility from a comparison reference. | **Intake/design:** state a capability profile and independently label board/toolchain/quality bindings only for the measured claim. Reviewer checks the two implications, not a brand string; preserve exact-artifact historical conditions. |
| F02 | Systemic; High / repeated / compiler/Studio/delivery / Now | [NW-29](https://github.com/Bateriusz/nodewerk/issues/84) exposed Cube-specialized linking despite editable film source. [NW-31](https://github.com/Bateriusz/nodewerk/issues/86) showed a normal saved child wasn't authoritative on the legacy route. Individual known-productions could pass without one untouched external non-Cube source doing *edit → reopen → compile → run*. | **Investigate/design:** run one representative trace before several films are authored. Name the source owner and every peer/consumer, verify saved edit changes native visual bytes without changing score, verify a neutral EXE/no template and a missing/wrong child negative. |
| F03 | Delivery blocker; High / repeated / planner, Windows and portable / Now | [NW-32](https://github.com/Bateriusz/nodewerk/issues/90) and [NW-33](https://github.com/Bateriusz/nodewerk/issues/93): the existing planner correctly rejected unowned runnable input; then real sample test collection lacked a functional owner. Enrolling artifacts and owning all tests were distinct checks. A bare sibling import is also susceptible when multiple samples collect. | **Investigate/validate:** in the same representative sample use the actual planner, full portable collector, exact-source extraction and independent ZIP verifier. Keep unique imports; don't disguise unowned source as documentation or drop its tests. |
| F04 | Systemic and actual blockers; High / repeated / world-film wire and native readers / Now | [NW-34](https://github.com/Bateriusz/nodewerk/issues/95): identical keyed wire AABBs but host-double split hierarchy differed. [NW-35](https://github.com/Bateriusz/nodewerk/issues/98): static live cached inverse had host-dependent zero cancellation. [NW-39](https://github.com/Bateriusz/nodewerk/issues/106): directly tracked unused inverse still serialized host-dependent bytes. Independent Linux verification rejected full Windows archives from source-approved revisions. Source approvals did not qualify those ZIPs. Previously representative graphs didn't exercise each split/static/tracked boundary. | **Design/validate:** link recurrent violations across tasks and PRs before the next patch; map producer→representations→consumers, then compare the first semantic row or leaf. Prove used vs unused fields, relevant ordering/rounding and tracks; preserve conservative geometry and legacy reader policy. Require the exact existing independent verifier, not a byte mask or relaxed tolerance. |
| F05 | Systemic; High / repeated / media, geometry and numeric contracts / Next | NW-36 had ten published author revisions, not ten interchangeable failures. R1–R4 include range, resolved support, dependency and signed-alpha issues; later near-boundary findings walked scalar taps, onset of tone amplification, cell/ray accumulation, terminal mean and bloom mean. The [per-head history](engineering-history.md#pr-102) distinguishes technical change requests from canceled or successful CI. See the [R6 review](https://github.com/Bateriusz/nodewerk/pull/102#pullrequestreview-6210822064), [R9 bloom finding](https://github.com/Bateriusz/nodewerk/pull/102#pullrequestreview-6211127575) and [R10 repair](https://github.com/Bateriusz/nodewerk/pull/102#issuecomment-7458915290). NW-38's [R7 change](https://github.com/Bateriusz/nodewerk/pull/105#issuecomment-7460275660) illustrates a different representability problem at animated authoring controls. Code/CPU evidence plus inferred FTZ is not a recorded hardware failure. Repeated narrow tests were useful but didn't cover the next relevant representation. | **Class-level sweep:** at repeated boundary findings audit the entire *affected* data path, inventory adjacent supported consumers, test before/after representability with ordinary and negative controls and legacy samples. Preserve the supported numeric claim; document a justified narrower domain if needed, not a generalized float library or endless threshold patching. |
| F06 | Systemic; High / repeated / reviews and CI / Next | Early NW-10 [manual merge rationale](https://github.com/Bateriusz/nodewerk/pull/35#issuecomment-7115476736) records inspection trouble on an approximately 46k-line change and diminishing full reruns. NW-15A [delta approval](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7293665797) and [full review on the same head](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7293982942) were different scopes: actual Studio audio-policy, bin work and FP32 consumer findings survived the narrow review. The later exact approvals are real and cover a different head. | **Scope and review:** name coverage and criterion/consumer map; don't reuse a diagnostic or local delta verdict for full-head acceptance. Keep the two independent exact-head reviews; inspect risky seams before the broad cycle. Escalate a review that cannot inspect, not a reason to synthesize approval. |
| F07 | Systemic; Moderate / repeated / CI cost and confidence / Next | NW-10A's [cold/warm closure](https://github.com/Bateriusz/nodewerk/issues/37#issuecomment-7130547156), NW-14A's [lane/ownership correction](https://github.com/Bateriusz/nodewerk/pull/56#issuecomment-7262782478) and NW-18's [observed profiles](architecture/0011-product-ci.md) show that a fast diagnostic can be valid but is not comprehensive. An [actual same-tick WARP divergence](https://github.com/Bateriusz/nodewerk/pull/65#issuecomment-7317153395) occurred on byte-identical builds; diagnostic reruns matching one side did not establish the first cause. In a separate [NW-23 failure](engineering-history.md#pr-74), a missing verdict input was downstream of a failed Windows seal, despite three ordinary uploads. A larger worker count or fixed minutes do not prove a win. | **Measure/route:** preserve independent jobs, exact setup/inputs and required checks; inspect the critical path and compare like-for-like wall and runner work. Keep failed attempts. Diagnose a reproducible fail or document a distinguishing transient hypothesis before rerun; don't dilute qualification. |
| F08 | Systemic; High / repeated / audio, playback and acceptance / Now | [NW-12 desktop decision](https://github.com/Bateriusz/nodewerk/pull/45#issuecomment-7223310925), [NW-20 B playback](https://github.com/Bateriusz/nodewerk/pull/68#issuecomment-7375748127) and [NW-21 artifact proof](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7426012510) establish different endpoints. A pending registry can coexist with a later owner disposition; B played on a packaged candidate, not an independently hash-attested replay of every later head. NW-22 [closed without merge](https://github.com/Bateriusz/nodewerk/pull/72#issuecomment-7383742138) because listening was worse, despite exact technical approvals. | **Accept by claim:** retain the authoritative forward sample clock, measured source/EXE and exact project disposition. Separate offline transport, native execution, actual synchronized capture/timing, and owner listening. No carrying a verdict across revisions without specific equivalence evidence and authority. |
| F09 | Product choice with systemic scope risk; High / repeated / release sample quality / Now | [NW-19](https://github.com/Bateriusz/nodewerk/issues/61) closed not planned with [a runnable route](https://github.com/Bateriusz/nodewerk/pull/66#issuecomment-7326269053); the independently scoped NW-20 reference route shipped. [NW-15 owner acceptance](https://github.com/Bateriusz/nodewerk/pull/58#issuecomment-7264424066) explicitly treated the work as a baseline with art deficits; [NW-27](https://github.com/Bateriusz/nodewerk/issues/82) superseded the low-poly goal after working playback. No evidence that source correctness should decide taste or that every shortcoming requires a new operator. | **Evidence by claim:** protect the authorized baseline and separate measurable behavior (for example a planted hoof) from opinion about its appearance. Use visual evidence only when the assigned engineering acceptance question needs it. Demonstrate a reusable capability gap before expanding the engine. A product judgment already reserved by the task remains distinct; no creative method or additional art approval is proposed. |
| F10 | Optional choice; Moderate / repeated / eligible RTX paths / Next | [NW-14 physical Ada disposition](https://github.com/Bateriusz/nodewerk/pull/53#issuecomment-7261338899) and [NW-23 native UHD arm comparison](https://github.com/Bateriusz/nodewerk/pull/74#issuecomment-7444142280) favor Common for production, not no DXR support. [NW-37](https://github.com/Bateriusz/nodewerk/issues/101) supplies an opt-in generic comparison; [NW-38](https://github.com/Bateriusz/nodewerk/issues/104) is reusable smooth geometry from a real authoring witness, not a prerequisite for every film. | **Opt-in decision:** use matched scene/profile/quality/cadence tests only for the claim, demonstrate capability and fallback, keep Common default unless evidence supports promotion. Record the rejected alternative. No linked future experiment or feature solely to fill a card. |
| F11 | Technical debt; Moderate / observed / onboarding and repeat evidence / Next | [Whole-film guidance](whole-film-export.md) describes retained animated cache policy broadly; [NW-39 writer](../tools/film_scene_table.py) deliberately changes an unused directly tracked portable slot. [Older procedural-audio example](procedural-audio.md) still gives an unsupported `--output` flag while the current [CLI](../tools/nodewerkc.py) takes positional graph/output. Historical pending manifests and newer acceptance receipts are both observed. No proof an operator followed the stale pages in a particular failure. | **Documentation exit:** put version/scope dates beside historical procedure, link a tested command and relevant current owner/reference. Spot-check exact evidence links and commands on a change; correct only affected claims. Don't silently rewrite fixtures, earlier evidence, or task state. |
| F12 | Systemic; Moderate / observed / access and coordination / Monitor | NW-21 [publication and exact workflow preflight](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7414399739) distinguishes a changed CI contract from publication authority. Early archive placeholders are unavailable publicly; incomplete audit evidence isn't a failed renderer. The repository has an explicit no-unauthorized-merge instruction. | **Blocker triage:** record the actual operation/path/error, scope and required actor; do not infer a website failure or re-route a denied write. Continue unaffected authorized work. Exact owner approval for principal or governance work remains separate from technical readiness. |

### Detail: earliest useful cross-boundary repro

The sample failures form a sequence of discoveries, not proof that one
additional proof would have found everything. A useful early vertical slice
uses one editable neutral two-cut project, one changed child and negative
closure; it then crosses planner, compiler, Windows runner and independent
verifier before expensive art work. Compare pegged source identities and
first differing wire bytes in context, not entire arbitrary Windows/Linux host
states. Extend that slice with a wire-tied BVH, a structurally zero static
inverse and mixed tracked/parent rows after those classes are known. The
first reproduction for NW-34 could not by itself prove NW-35 or NW-39;
a class sweep around portable struct serialization could plausibly have
made further cases cheaper to find. Do not give the process hindsight
credit for pre-existing unsupported examples.

### Detail: why narrowly recurring patches were rational but costly

NW-36's independent reviews prevented real numeric contract divergences.
Several earlier exact revisions had substantive P2s not visible in
representative renders: per-cell and per-ray subnormal energy could add to
a normal integral; a direct normalized divide could double round; the
same choice remained in a later bloom neighborhood. Preserve proven
regressions, but after a recurrence make the full impacted numerical
contract one reviewable design artifact. In particular ask where narrowing
happens, if later accumulation/gain can amplify loss, how threshold ties
are classified, and which GPU operation guarantees are relied on. Test the
worst allowed admitted count/extent or a narrow derived bound, ordinary
inputs and actual native cutoffs when the hypothesis is device-sensitive.
Keep physical claims separate. The narrower scoped R10 integer mean is
evidence that a shared remedy could serve both consumers, not a reason to
build a general arithmetic layer or promise exact equivalence for geometry.

## Residual risk and adoption

1. **Current release candidate qualification:** the cutoff leaves sample and
   optional work with different head/review/native/acceptance states. Recheck
   the actual PR and state when it is acted on; don't extrapolate this
   snapshot. Same-artifact truthful qualification remains the immediate
   protection, not an across-the-board pause.
2. **Evidence durability:** some older reviews and raw returns are missing
   publicly or tied to archived sources; older manifests may deliberately
   describe pending evidence. A lightweight public sanitized index for
   future exact-hardware receipts could help, but measuring authors'
   adherence or introducing new infrastructure is not part of this PR.
3. **Potential future scope, not tasks:** a periodic stale-link/authority
   check, a stronger representative editable fixture when a *new* exact
   consumer appears, or tooling to emit the existing receipt rather than
   retyping it may be worthwhile when shown to reduce errors. Use the
   existing planner and verification tools; don't add any job or open work
   automatically. These are candidate decisions for the owner.
4. **How the process was exercised:** the
   [retrospective exercises](engineering-playbook.md#worked-dry-runs) cover
   the neutral film trace, routing, cross-platform determinism, optional
   capabilities, engineering versus perceptual evidence, bounded owner
   deferral and a light doc correction.
   These exercises test whether a control would have changed a decision,
   whether its trigger is proportionate, and whether the proof can be
   produced without a redundant build or an owner interruption.
