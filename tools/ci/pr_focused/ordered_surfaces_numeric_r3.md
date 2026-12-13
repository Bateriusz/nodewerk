# NW-43 / RDL7 numeric correction R3 — corrected proof revision

**DESIGN ONLY. The published implementation remains on numeric HOLD.** This is a bounded correction to the approved [R2 design](https://github.com/Bateriusz/nodewerk/issues/238#issuecomment-7678601254), following the three independently reproduced counterexamples recorded in [PR 242](https://github.com/Bateriusz/nodewerk/pull/242#issuecomment-7679247203). It requires independent Astra and Sol DESIGN decisions and coordinator PROCEED before integration of the arithmetic correction. The private shader experiment described below is an isolated, reversible design spike, not a shipping implementation or a native observation.

The authorized complete shot remains **141 placements, five material roles, four image chains and eight authored lights**. RGP1/RDL7 layout, source vocabulary, accepted geometry/UV edits, six-array limits, one shared main depth, material/pass order and the full source/profile qualification remain R2's contract. Existing RDL1–6 emitted behavior remains unchanged.

## 1. Defects and the chosen boundary

At published head `0a6b1e0d55d6d17005d3294898093b8652d8cfd7` (tree `7bfa7c53cab35f905ddbdcb37285cf904abb691f`), `precise` preserved operation ordering but left dynamic Sin/Cos/Atan and a variable cap reciprocal. The exact same tree was reviewed as local commit `fc168f25e406d45e5aae5cf159cc4eff684f934a`.

| Counterexample | Actual consequence | R3 correction |
|---|---|---|
| Source background VS 2096, local tick166956, instance0, vertex1780; allowed Sin/Cos errors below .0008 | .0861819503 world displacement, exceeding .02 | Fixed, bounded quarter-turn polynomial sine/cosine, used by all RDL7 camera/model/shadow Euler calls |
| Sphere27×20 scale4, offsetX−4.423782229423523e−9; permitted reciprocal word `0x3d17b425` instead of `0x3d17b426` | Cap q.x crosses zero and raw U changes0→1 | Freeze nearest-even binary32 reciprocal words for all N8–32 in the fixed sphere kernel and CPU references |
| Valid negative minimum-subnormal offset word `0x80000001`; q.x is−0, q.z<0 | CPU reference U1, emitted comparison-based atan2 branch U0; native input FTZ adds another divergence | Bit-defined subnormal offset handling and sign-bit quadrants; preserve raw U0/1 without wrap or seam repair |

The independent countermodel receipt SHA256 is `8d750add5d9c501e6755c1ea1782520ec91a0ff43f0450098db784386bcf1799`. The source graph SHA256 is `18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74`; the ordinary source sphere packet is `a03ba4d041b7f4db99b6bb3235264679cdc11613c66466296d4734b4c14a04a7`.

### Alternatives

Leaving `precise` with dynamic trig is disproved. Reclassifying the result as an adapter-only .02 guarantee would reduce the agreed Common arithmetic claim and would leave the exact UV seam defects. Rejecting every subnormal offset would change accepted edits without solving reciprocal-dependent cancellation between normal controls. A full uint32 software binary32 add/multiply implementation could emulate all exceptional inputs, but introduces rounding/carry/underflow machinery and substantial repeated INIT work unnecessarily.

R3 uses native precise RNE on a finite domain proven to stay normal, plus one bit-defined offset exception where a subnormal control would otherwise be an arithmetic input. This is the smallest boundary supported by the complete finite trace below. It preserves the already accepted packet semantics; it does not depend on native hardware ignoring its input FTZ rule.

## 2. One explicit arithmetic contract

The authoritative D3D11.3 specification [§3.1.3.1](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#3.1.3.1%20Partial%20Listing%20of%20Honored%20IEEE-754%20Rules) expressly gives basic add/subtract/multiply the same nearest-even requirement as IEEE, with .5ULP accuracy. R3 relies on that stated RNE rule, including ties. It does not interpret .5ULP as permission to choose either halfway result. [§3.1.3.2](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#3.1.3.2%20Complete%20Listing%20of%20Deviations%20or%20Additional%20Requirements%20vs.%20IEEE-754) requires signed input/output FTZ and permits division to use a one-ULP reciprocal followed by multiplication. Raw load/move/bit operations do not consume a float arithmetically.

Microsoft's [precise documentation](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx-graphics-hlsl-variable-syntax) governs contributing-operation ordering. The actual DXIL must also be inspected: separate primitive-position multiply/add operations have no fast/reassociation/contract flags; relevant intrinsic calls carry precise metadata. An explicitly emitted FMad in matrix `mul` is bounded using its permitted worst separate-operation expansion, rather than represented as a correctly rounded elementary operation.

### Finite position closure

The companion probe independently replays arithmetic from canonical topology/control tables and audits every position result against exact rational arithmetic and its neighboring binary32 values. It covers **all525 sector/stack combinations and box levels1/2/3**, including original cap accumulation order. This arithmetic audit consumes the canonical tables; it is not a second topology proof. The independent R2 half-edge/anchor evidence continues to own topology.

| Complete finite result | Bound / count |
|---|---:|
| Position add occurrences |84,978|
| Position multiply occurrences |399,906|
| Exact addition halfway occurrences |10,895; all selected result words have even mantissa LSB|
| Nonzero intermediate minimum |6.007516813409711e−20|
| Nonzero final sphere coordinate minimum |1.9224053802911075e−18|
| Minimum nonzero sphere coordinate after any admitted scale≥.25 |4.806013450727769e−19|
| Conservative minimum nonzero adjacent-normal cancellation gap |2.5849394142282115e−26|
| Maximum coordinate magnitude |.5|

The concatenated canonical position-word digest is `a5cfa53d99cc9e5219407a46443acfc10ecfb2f7a2f1774dafd075db68289cf1`. The per-case receipt records counts and halfway occurrences, not only the aggregate. No nonzero position intermediate is near the normal/subnormal boundary. Exact nearest-even `1/N` words are fixed for the25 possible N values; they are code constants, not added packet fields or final geometry tables.

For `scaled=RNE(position*uv_scale)`, the minimum is attained at scale.25 by monotonicity. The smallest binade below the nonzero product gives the conservative adjacent-normal spacing above. If an opposite normal offset nearly cancels a nonzero product, the result is either exact zero or separated from zero by at least that spacing. If the product is zero, a normal offset remains normal. Thus a subnormal result cannot arise from two ordinary nonzero normal operands on this path.

All three consumers—Python admission/reference, native C++ admission/reference and HLSL—will spell out the same offset operation from the **raw control word**:

1. If its exponent is zero and mantissa nonzero, inspect the product bits. A ±0 product yields the offset's sign as a signed zero. A nonzero product is returned unchanged.
2. Otherwise perform the ordinary separately rounded addition, including true +0/−0 control words and their IEEE addition signs.

The first case is exactly the existing output-only staged FTZ result. The largest subnormal offset is orders of magnitude below half of the proven minimum normal spacing; it cannot change a nonzero rounded product. No floating operation consumes that subnormal word. The rules also avoid dependence on a host process's denormal mode. Accepted packet bytes, numeric rejection conditions and existing normal/UV semantics stay intact.

## 3. Bounded trig and raw cylindrical U

### Euler

For each turn value, read its sign bit and reduce its absolute magnitude. Set `q=floor(4*abs(turns))`, compute `r=abs(turns)-q*.25`, and, if `r>.125`, subtract .25 and increment q. Powers of two and the nonnegative Sterbenz subtractions make the reduction exact on normal operands. This deliberately avoids `floor(4*t+.5)`, whose rounded addition can choose the neighboring quarter at a boundary. Input subnormal turns flush to zero with negligible absolute angular error; they do not have a UV branch consequence. The admitted model/instance turns and the camera's finite Hermite hull fit safely inside the uint quadrant range.

Compute `a=r*float32(2π)`, `z=a*a`, then ordered Horner polynomials for sine through degree11 and cosine through degree12. Coefficients are the nearest binary32 words of the exact alternating Taylor coefficients. Map q modulo4 by swaps/sign changes and finally restore the input sine sign bit. No dynamic Sin or Cos remains in the RDL7 Euler helper.

The rational coefficient/rounding/remainder calculation encloses sine error by1.902e−7 and cosine error by2.092e−7 for the whole reduced interval. Use the outward **2^-21 per-component bound** in subsequent matrix proofs. Coefficient error, every separately rounded operation, multiplication by the rounded tau, and the degree13/14 remainder are included. Point sampling does not supply this bound.

### Cylindrical U

Let `ax,az` be magnitudes obtained by clearing sign bits in the canonical q.x/q.z words. The existing axis admission guarantees a nonzero normal maximum. Form `t=min(ax,az)/max(ax,az)`. For t>.5 reduce by `(t-1)/(t+1)` and use π/4+atan(r); otherwise use r=t. Evaluate the alternating atan polynomial through degree19. The maximum |r| is .5; the remainder is bounded by |r|^21/21. Strict division includes the documented reciprocal-plus-multiply error; any tiny ratio flushed to zero is covered in the absolute bound.

Form **raw U directly from the signed quadrants**. After dividing the nonnegative acute angle by tau, exchange axes with `.25-u`, then choose `u`, `1-u`, `.5+u` or `.5-u` using q.z/q.x sign bits. This is the same unwrapped cylindrical branch, not `frac`, a clamp, or a mesh seam fix. For q.x=+0/q.z<0 the result is exactly0; for q.x=−0/q.z<0 it is exactly1. The source branch-crossing interpolation remains present.

The bound includes coefficient and arithmetic error, the ratio/reduction, constant rounding and comparison with the existing separately rounded CPU atan2/divide/subtract reference. It is below **1e−6 in U**, inside R2's2e−5 target. V remains the canonical separately rounded `-q.y`. Atan/atan2 is absent from the new sphere kernel.

## 4. Normals and source boundary enclosure

Normals retain the admitted box and sphere weighting rules. The interval probe admits the full one-ULP reciprocal and relative2^-21 rsqrt error from [D3D11.3 §22.10.19](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#22.10.19%20Reciprocal%20Square%20Root) and propagates outward binary32 intervals through every multiply, ordered add, squared length and normalization. Across every alias of all528 prototypes, the largest component error against the staged reference is **1.609325409e−6** (box level2, alias9, componentZ). Every accepted accumulator remains strictly above its guarded threshold. This leaves R2's2e−5 target unchanged and is independent of observed WARP agreement.

The source-specific transform calculation then binds the actual emitted sequence: `j*normal_step`, normal displacement, j accumulated matrix products, inner and batch scales, affine model stages, Hermite camera, common translation, subtraction and view rotation. It uses a conservative Euler Frobenius error2^-17, ordered dot-product rounding, and a matrix recurrence of at most9.179e−6 relative norm error per repetition. The source background has six repetitions and scale71.555; foreground shells have20 repetitions with their actual inner/model scales. It does not assume each repeated float matrix is exactly orthogonal.

The source sphere radius is enclosed from the exact rational sum of squares of canonical position words: its outward radius is .5000000218988532, rather than an assumed .5. The recurrence separately charges `RNE(float(j)*normal_step)` and the following normal multiplication. For the source, the signed distance-rounding errors at j6 and j20 are −2.3283064e−10 and +4.6566129e−10. The resulting maximum new-surface world boundary error is .002347505 rounded outward; use **.0025**. The complete relative view bound, including the two-key camera and common translation, is .003044152 rounded outward; use **.0035**. Both fit R2's .02 envelope. The world reference is the exact orthogonal transform at the **actual canonical staged track inputs**; this is a radial/boundary enclosure. It is not a pointwise identity to ideal unrounded tracks or to the original player. The radial bounds hold for every admitted rotation angle, so model-track interpolation cannot invalidate them; source clock/track correspondence and the compact source-matrix residual remain separate qualification obligations. The main source-order proof concerns the opaque/body and background boundaries; the earlier lit depth does not reverse their relative ordering. The lit geometry families' existing obligations remain in force. The compact satellite Euler representation and original source arithmetic remain an independently measured adaptation, not an original-player bit-identity claim.

### Depth scope and the edge qualification

This revision explicitly corrects an overbroad possible reading of R2's depth sentence. The source radial separation argument plus a scalar FP rule does **not** prove a universal3e−6 error at every rasterized pixel on every conforming device.

For **z≥near·(1−4u), u=2^-24**, using the same computed view z as w, the emitted `RNE(RNE(z*A)-B)/z`, with actual rounded near/far coefficients, has a projection-depth error below **3.60e−7**. Viewport MinDepth0/MaxDepth1 does not add a nontrivial scale, and D32 adds no format conversion. The bound does not apply to an arbitrary normal z, a behind-camera vertex or a separately clipped vertex without an additional clipping bound. This certificate supports the analytic geometry/projection separation; stable-interior qualification must additionally enclose projected vertices, viewport rounding to1/256 pixel and the conditioned barycentric/depth calculation. It must demonstrate a combined bound≤3e−6 for the **identified stable samples**. It cannot inherit that bound by calling an arbitrary triangle interior stable.

[D3D11.3 §15.16](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#15.16%20Rasterizer%20Precision) specifies snapped xy and applies FP rules to attribute interpolation. Those statements do not fix a universal well-conditioned barycentric algorithm for arbitrarily thin or clipped triangles. Consequently clipping, cap/seam edges, thin triangles and samples whose coverage changes under the outward screen-space enclosure remain R2's **separate native edge/order witness**. Compare both pass orders using the same actual geometry, clipping, viewport, raster and adapter path; retain changed-pixel support, pre/post-clip records where applicable and the in-front negative discriminator. A discrepancy is investigated, not automatically assigned an edge tolerance.

The .02 and3e−6 numbers are retained. The corrected claim is a universal emitted-arithmetic envelope plus explicitly scoped stable-sample proof and observed same-path edge/order behavior. There is no universal per-pixel, original-player, or physical GPU acceptance claim. Source adoption stays blocked if the required stable-interior or edge/order evidence fails or is missing. This is a disclosed clarification of qualification scope under the owner's authority to correct criteria, not a statement that the missing raster evidence already passed.

### Fixed, nonvacuous stable sample admission

R2 required fixed crop interiors but did not publish literal coordinates for the new complete shot. The companion geometry-only preregistration now freezes the following 3×3 FHD crops **before any native pixel comparison**, using the unchanged six R2 source ticks and the actual `(240,0,1440,1080)` content viewport within the1920×1080 target. The generator checks both camera zoom keys equal1 and excludes vertices outside the near/far/depth and content-viewport bounds. Bounds are half-open `[left,top,right,bottom)`:

| Local tick | Fixed crop |
|---:|---|
|0|[971,309,974,312)|
|38260|[986,288,989,291)|
|250434|[970,261,973,264)|
|292174|[960,251,963,254)|
|302608|[962,234,965,237)|
|333912|[982,246,985,249)|

All54 samples are required. Every crop pairs its recorded central opaque triangle with the recorded triangle from each of the seven background layers. The immutable manifest is `ordered_surfaces_stable_crops.json`, SHA256 `87b9d0bc4bf481712fc2887b82f263ed21e49472e1802a2a1b3b0f19a20f88d4`; its separate geometry-only generator is `ordered_surfaces_stable_crop_probe.py`. The nominal source depth gaps are .0092152–.0098365. These are geometric preselection results, not native observations or completed final arithmetic certificates.

For each selected projected triangle use `M=[q0−q2,q1−q2]`. The **final** independently regenerated post-VS and clip/snap enclosure must first prove that every selected vertex lies inside the relevant clip planes and its coordinate deviation, including the1/256-pixel grid, is at mostδ=1/128 pixel from the preregistered reference. This ceiling is frozen before capture; it is not enlarged to admit a result. Let `β=4δ||M^-1||∞`. Requireβ<1 and use the resolvent bound `Δb∞≤3δ||M^-1||∞/(1−β)`. Every barycentric coordinate at all nine crop centers must exceed twice that bound, so the complete neighborhood retains its triangle ownership and coverage. Propagate `Δb` against the vertex **depth differences**, then add the certified actual vertex/projection and interpolation arithmetic errors. The combined stable-depth interval must be≤3e−6 and native stable depth must agree with that interval.

The nominal geometry receipt has maximumβ=.011816 and maximum depth perturbation6.525e−7; these leave useful room but do not grant the final≤3e−6 certificate. Recompute the certificate from the integrated emitted operations and observed initialization inputs before pixel acceptance. All54 samples, all seven paired layers and their triangle identities must pass. An empty set, removal of a failed crop, post-capture coordinate reselection, or relabeling one of these samples as an ignored edge is a failure requiring review. The remaining full-frame samples form the complementary edge/order witness; nothing is dropped from the two-order comparison. R2's cap/seam/clip controls, earlier independent source/clock controls and in-front negative discriminator remain required.

### Generic continuous radius128 admission

No radius cap or admission rule is enlarged. For this proof use the tighter outward sine/cosine bound2.10e−7 (the rational bound above is below2.092e−7). It gives Euler norm error≤3e−6, a repeated-matrix factor≤4.550e−6 per step, and31-step error≤.000141042. Charge both extrusion multiplications, output-normal length deviation≤2^-20, offset addition, final vector multiply and both scalar scales. The full pre-model relative radius expansion is≤.000142833; use .00015.

The complete finite trace gives maximum sphere radius .5000000413652482 and minimum maximum-radius .4999999932575081. Thus the raw shell radius is bounded by `(.500001+.31)*4*96=311.040384<312`; the relative calculation uses a conservative denominator.49. Existing `_repeat_radius` is at least1, so it cannot reduce this analytic base. If the first model stage has largest scale s, admission bounds its relevant scaled radius by `min(128,312s)`. The unreserved arithmetic expansion is at most `.00015*min(128,312s)+.00055`; the latter includes each nonuniform model scale, bounded Euler/dot and translation addition (derived≤.000513701).

Existing admission already reserves `.015625*(1+s)` through the initial and first-stage1/64 allowances. The least margin occurs at `s=128/312`: existing padding .0220352564 exceeds error .01975 by **.0022852564**. At other admitted s the margin grows. Each following stage has its own1/64 reservation versus≤.00055 arithmetic error. The current continuous radius128 predicate therefore remains valid throughout the full generic31-repeat domain, without tightening accepted controls or relying on a host libm matrix as the GPU approximation.

## 5. Representation, work and compatibility

The fixed prototype kernels still have two802×float3 shared arrays (**19,248 bytes**), one64-thread group, the same barriers, loops, writes and typed topology payload. No final geometry, normal or UV data is embedded. The25 reciprocal words add100 bytes of immutable constants; no packet resource or section grows. The box kernel's compiled bytes are unchanged in the isolated spike. The sphere's extra per-expanded-vertex arithmetic is a fixed degree19 Horner evaluation and three bounded raw-word offset tests; there is no softwarefloat loop or per-frame geometry work.

Pinned DXC1.8.2407, ordinary `-HV2021 -O2 -Qstrip_reflect -Qstrip_debug`, compiled the isolated source-bound spike:

| Role | Previous DXIL bytes | R3 spike bytes | Relevant result |
|---|---:|---:|---|
|Box INIT605|4404|4404|Identical DXIL SHA256|
|Sphere INIT606|4124|4788|Atan removed; cap reciprocal is a frozen word|
|Shadow VS2000|4680|5324|Three Sin and three Cos removed|
|Background VS2096|6628|7828|Six Sin and six Cos removed|

Sphere static IR counts change from33/20/11 multiply/add/subtract to44/30/14; fdiv count remains4, with a different closed purpose. These are static code counts, not dynamic timings. The camera spike uses250mul/149add/73sub versus156/81/43, with two divisions in both; its repeat loop is unchanged. The new sine/cosine pair costs at most15 multiplies and11 adds before quarter reduction/mapping; constant source rotation steps can still fold. No performance or startup improvement is claimed.

The spike inspection rejects fast/reassociation/contract flags and confirms no Sin/Cos/Atan in the affected roles. It retains and explicitly bounds rsqrt and strict fdiv. Camera matrix `mul` emits precise FMad operations; the view bound includes their worst permitted expansion. RDL1–6 helpers are not replaced globally: a new RDL7-only helper is injected into the new surface camera and shadow wrappers. The full ordinary source/profile package counts and budgets are rechecked after actual integration, not inferred from the four-role experiment.

## 6. Implementation and qualification plan

After both independent DESIGN approvals and coordinator PROCEED:

1. Add the RDL7-only numeric helper; use it in new camera/model/shadow Euler roles and sphere UV. Freeze the same25 reciprocal words and define the raw-offset operation in Python and C++ references. Preserve packet bytes, accepted edits, old emitted text and numeric guards.
2. Retain neutral regressions for all three countermodels, signed ±0/subnormal controls, adjacent cancellation and quarter-turn neighbors. Keep canonical topology/reader tests. Inspect actual generated DXIL for fixed kernel identities, flags and intended operations. The exhaustive finite arithmetic receipt is a source-independent generic proof; complete authored-shot comparisons remain explicit qualification.
3. Use the already approved bounded INIT observer to capture actual VB, IB, every indirect argument and all four complete mip chains. Independently receive exact source/package/program/adapter/fence/retirement identities. This witness cannot substitute for the universal arithmetic proof, and a CPU oracle alone cannot substitute for the native observation.
4. Continue R2's direct/linked A/B/A, edits/reopen/undo, complete141-placement source and real FHD/QHD/UHD exports. Bind the compact satellite-matrix residual, source ordering/stable/edge tests, exact subtract joins and full artifact identities. No new workflow or mandatory production-fidelity job is added.

CPU preparation, independent private exports/reconstruction and tool setup use the existing bounded owners at the earliest safe point; common immutable setup is reused. Adapter captures remain serial for shared WARP state and comparison identity. The new proof files are disposable focused paths and leave the final integration diff once their enduring neutral regressions and attempt evidence are preserved. No enlarged timeout, copied scheduler or permanent per-task benchmark is introduced.

**Stop conditions:** any finite trace outside the claimed RNE/normal closure; mismatched signed branch; an emitted operation outside the bound; inability to meet the source boundary or identified stable-depth bound; unaccounted edge/order difference; native observer identity/fence failure; an admission/byte-compatibility regression; or missing ordinary source/profile evidence returns to coordinator and independent review. This correction does not itself close PR242 or any native/physical acceptance gate. The final exact published head still requires two independent FINAL approvals and the current required Ready integration verdict.

## Reproduction

The disposable companion files are `ordered_surfaces_numeric_probe.py` and `ordered_surfaces_shader_spike.py` beside this note. With the full source graph regenerated by the existing authenticated source helper and an ordinary pinned DXC executable:

```text
python tools/ci/pr_focused/ordered_surfaces_numeric_probe.py REPO_ROOT OUTPUT/numeric-probe.json --normals --graph SOURCE_GRAPH
python tools/ci/pr_focused/ordered_surfaces_shader_spike.py REPO_ROOT SOURCE_GRAPH PINNED_DXC OUTPUT/shader-spike
```

The first writes the complete finite per-case receipt, the generic radius reserve and the source transform projection; the second writes the four original/candidate shader pairs, actual DXIL/disassembly and their identity/cost receipt. Their outputs are investigation artifacts, not hosted or physical success receipts. Neither command modifies engine files or a shipping source.

The geometry preregistration can be independently regenerated with `python tools/ci/pr_focused/ordered_surfaces_stable_crop_probe.py REPO_ROOT SOURCE_GRAPH OUTPUT/stable-crops.json`. It reads no image capture.
