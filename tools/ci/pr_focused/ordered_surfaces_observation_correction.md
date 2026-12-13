# Source observation correction: original instance IDs and complete depth owners

**Proposed bounded correction to the disposable first source arm.** R2/R3a
arithmetic, authored source and shipping behavior are unchanged. Independent
Astra/Sol disposition is required before the corrected native dispatch. The
first-arm failure remains failed; its bytes are retained under the original
run identity.

## Exact failure and source

Run `49164961693/1`, source `ddf489e928e0a9577f9728cd584adebba487f89f`,
actual base `5b31c99f8a9b3096f779a28f4879cb1bb1bd2e98`, stopped after
13 complete ordinary order frames, two accepted isolated frames and a third
isolated frame containing nine literal D32 clear words. Artifact ZIP SHA-256:
`3f3a0a037f92b582275c81758ea1901b603e14071b06934e4cc49fb00287c110`.
The earlier LF and missing-NumPy failures retain their separate identities
`49163215188/1` and `49163957302/1`; those fixes did not change these samples.

Full editable source:
`18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74`.
Frozen six 3×3 crops, all 54 pixels, and all eight original target layers remain
manifest `87b9d0bc4bf481712fc2887b82f263ed21e49472e1802a2a1b3b0f19a20f88d4`.
Actual source NWP:
`aed1cc8a318f18641eb43f9ef689bbf76001dbed098f56a0c66f4738b292d2f7`.
All 59 INIT buffers match across the two observed sessions, including VB
`936f8d324eb6507e8fcf9ef00ae3e847b2a4cd2d267a1118257d8aa1fd001980`
and IB `258530367f8c414da66912f2c6672616175f97e79af3ba0ee8874b1cabebb05c`.

## 1. Observe the intended instance with the original shaders

The failed target is tick 0, row 48, instance 1, triangle 684. The old diagnostic
submitted `[3,1,19932,0,1]`. Microsoft’s completed
[HLSL extended-command-information specification](https://microsoft.github.io/hlsl-specs/proposals/0015-extended-command-info/)
explains that `SV_InstanceID` excludes API `StartInstanceLocation`. The old
probe therefore evaluated instance 0, whose triangle is outside this crop.

Use the original VS/PS and actual indexed triangle, drawing the ordinary
instance-ID prefix:

```cpp
DrawIndexedInstanced(3, target_instance + 1, first_index + 3 * triangle, 0, 0);
```

This produces IDs 0 through the target. Other draw rows remain suppressed.
The receipt records the real prefix count and target ID; it does not claim
that earlier same-row instances were suppressed. Original shader bytes,
raster/culling/viewport, depth comparison and the existing diagnostic
write-mask override remain explicit. No replacement shader or new semantic
is introduced.

The source/actual-INIT bound prefix proof covers every original target:
48 cases, 126 earlier-instance triangles and 1,134 pixel comparisons. All 96
clip-excluded triangles have a strictly negative common homogeneous clip
halfspace. The other 30 are disjoint from all nine crop pixels under the
unchanged 1/128-pixel coordinate enclosure, including the existing 1/256 snap
allowance. This needs no assumption about earlier-instance depth order.
Every target retains its original coverage and depth certificate.

The corrected receiver independently recomputes these exclusions from its
own bound source and actual INIT. Any unproved target/prefix, changed index
or missing case rejects the attempt. The earlier diagnosis is evidence for
the correction, not a substitute for the new native prefix observation.

Proof identities: prefix result `0b6ee67f369e2ba0b185b93b04c15c7ed4432a5ecf8437997ea1d9db7bd032ba`;
fixed-case CSV `7fc7e17e2831892ca1ab40a30df79e6e38b02ac48cadf4a910ee4b1152e98894`;
target interval receipt `a82ce37ce31bfd196f386a9f33f2fcea5905cc38a292fe807e90c2d661994f5b`;
independent exact-rational endpoint recheck
`e9a0f0b569eb54c2a859d9e3efaf315782e57c45c3b99c0fa3dba3b3a5d23bd4`.

## 2. Bind full-scene depth to the actual opaque owner

The previous `ordinary depth == selected body depth` predicate omitted
existing legacy ambient geometry. Complete-source enumeration using the
actual VB/IB identified these nearest rows at every pixel in each crop:

| Tick | Existing crop | Expected nearest row / triangle |
| ---: | --- | --- |
| 0 | [971,309,974,312) | legacy ambient 24 / 93 |
| 38260 | [986,288,989,291) | legacy ambient 25 / 17 |
| 250434 | [970,261,973,264) | legacy ambient 25 / 30 |
| 292174 | [960,251,963,254) | original body 44 / 693 |
| 302608 | [962,234,965,237) | original body 44 / 220 |
| 333912 | [982,246,985,249) | original body 44 / 251 |

Add exactly three isolated legacy-winner observations at the first three
unchanged crops. Bind their original row, state, VS/PS, index/vertex words,
clock and real D32 copy/fence. Require all nine values to be finite and
nonclear, and require **bit-exact equality between ordinary full-scene D32
and the corresponding isolated expected owner** at all 54 pixels. The last
three owners reuse the original body observations. The first three ordinary
values must also remain no farther than the separately observed body target.

The complete-source nominal replay supports the owner diagnosis; it is not
a universal outward legacy-curve envelope. Its report includes every pixel’s
nearest candidates, coverage/runner-up margins and measured residual. It
matched the preserved ordinary depths within 9.54e-8, but that is a diagnostic
measurement, not the new acceptance tolerance. The added legacy observations
have an independent exact native depth-identity gate. The R3a interval helper’s
restricted two-key/new-surface assumptions are not applied to legacy curves.

Replay script SHA-256:
`f10bdb78323d61ed02e13bb8c63cf7e46164808495b2a3273936528b2b691491`;
complete replay receipt:
`10127348a2eebdfeba8edfca5abd4222df6965ead6951c42e44065636e935402`.
The corrected receiver re-derives and records the complete-source selection
from source and actual INIT; native bit-exact equality is the owner gate.

## 3. Preserve the numerical, order and custody gates

All original eight-layer × 54-pixel observations still satisfy
`2*A + abs(observed - nominal) <= 3e-6`, with the same actual-INIT/emitted-operation
certificate, unchanged 1/128 coordinate ceiling and original nonvacuous
coverage. Every background remains at least .001 farther than its selected
body. No target, pixel, layer or problematic triangle is removed or replaced.
At the observed maximum A = 1.1215103152325402e-6, the remaining allowed absolute
measured displacement is 7.569793695349196e-7; the predicate does not change.

All six complete RGBA/D32 order pairs and the tick-zero return remain
byte-exact. The neutral foreground discriminator must still respond to order.
The frame inventory becomes 66: 13 ordinary full-source, 48 original isolated,
three added legacy-owner and two foreground-control frames. Ordinary package
and source bytes are unchanged. The observation retains Common WARP scope,
full INIT custody, actual launched EXE/adapter, exact command/report inventory,
real D32 footprint and retired readback fences. No original-player bitmap or
physical-GPU claim is made.

## 4. Remove repeated validation work without extending deadlines

The original Python `diagnostic()` repeatedly reparsed ownership and
canonicalized static legacy geometry for every selection and report. This
accounted for the observed multi-second command gaps, despite millisecond
isolated GPU work. Construct one immutable diagnostic context from the
validated decoded package and its complete ownership parse, then pass that
context to actions, selection reports and copy checks. The context is bound
to the exact package object; a foreign object is rejected. Compare every
otherwise unchanged action/report byte-for-byte and include the foreign-context
negative. All public decoding and source/ownership validation remain required.

This is temporary observer preparation reuse, not a shipping decoder cache
or validation bypass. Existing setup/source/native/retirement/receiver
deadlines stay unchanged, including the 300-second native phase. Retain the
actual phase timings and first failure after confirmed process retirement.
The second source/link arm remains separately required; this correction does
not inherit its acceptance or replace final independent reviews and Ready CI.
