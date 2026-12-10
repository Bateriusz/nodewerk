# Layered local materials: matched Common controls

This synthetic fixture uses the ordinary FHD Common film export and the
repository's existing procedural step score. It contains no capture or
original demo assets. The five cues use stock, layered, stale-factor,
stock, and layered source in that order. The last is a second occurrence
of the same authored layered child. All five use identical packed scene
data; the middle cue changes only the authored wash-phase control.

The mirrored, rotated center panel has a dedicated material slot and is
directly lit. The two stock panels have their original material slots,
outside the range of both lights. The package check binds every selected
Common role to the editable source and independently replays the
scheduled shader programs. The stock and stale-factor controls are
not alternate production materials. This fixture is not a .kkrieger
remake, visual-acceptance case, or physical GPU performance measurement.

## Accepted conditional magnitude claim

The v2 admission proof bounds selected material arithmetic and the complete
mixed sample/bloom/tone chain, conditional on the ordinary producer domain.
It counts every potentially contributing lamp on every used material. Only
postlight slots receive a factor bounded by two; stock and v1 slots retain
factor one. A componentwise envelope over every material and the miss path
feeds one shared effects proof, including the unnormalized mixed bloom sum
even when Common bloom gain is zero. No lamp-exclusion, shadow, disjoint-flash
or signed-cancellation assumption removes a light contribution.

The unchanged Common domain requires finite hit and prepared light positions
inside their consumer-specific outward domains, a finite normalized incident
ray, and finite positive-normal evaluated squared lengths with finite
predecessors for reached stock geometric/shading/half-vector normalization.
Reached light distance has `EPS <= d < range`, with positive normal range.
A zero gradient, zero stock half-vector or squared length flushed to zero
does not satisfy that premise. The existing v1 bump certificate and selected
v2 normal/half-vector guards remain. Copying an invalid original normal
through the v1 helper does not establish a valid input.

CPU uses its separate double-precision transforms, operands and operation
order. Its existing finite normalization length at or below `1e-12` returns
exact zero and belongs to the CPU domain. Nonfinite/overflowing normalization
predecessors do not. This CPU zero result says nothing about a native Common
zero-gradient result. Normalized components fit `5/4`, direct dots fit 5,
and the Common saturated and CPU unclamped shine results fit 2. At saturated
zero, Common power can legitimately pass through `log(0)=-inf` before its
zero result; this is not a proof that every internal instruction is finite.

This explicitly replaces the former unconditional R3 legacy-domain claim
under the [owner adoption and coordinator readiness](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7578852076).
Admission and finite sampled output do not prove the premise for every ray.
The universal legacy-normal/half-vector domain remains unproved. No shader,
runtime normal guard, NaN handling, geometry, traversal, shadow or scene wire
behavior changes to manufacture that claim.

## Source-backed room control

`fixtures/nw13/solid-postlight-room.nwgraph` is a test-only child of
`samples/nw45-stairwell/end-gallery.nwgraph` at #120 source
`8d41f9617e53c07f87c10f2078c7801a4f9ff4b4` (original SHA-256
`f5dea23af5663d8c4d024407b21f78ec903b418cc6736f1d4a6d3e13c87b0b83`).
It retains all 200 objects, six lamps, cameras, clocks and radius-one bloom.
The north terminal wall gets a cloned material and the approved postlight
option; seven other original brick receivers retain their bindings. The
candidate SHA-256 is
`3f0046694fe0e6444b3510ec944d5e7dfa025acb988ca5720ff664400553c44e`.
Removing only the option and restoring solid-surface version 1 produces the
matched clone/rebind control, SHA-256
`818ed67aa262e02a3c4062476102f0ff91c168a28ea2ac05c5f8e227910b1a79`.
Both pack to the same 43,668-byte scene, SHA-256
`db1f74017cdc62378373bc814e49eb743ade3c63138d602fc2638936897018be`.
The original unmodified graph lacks the clone and is not the scene-byte
equality control.

The portable test checks actual lit stock box and CSG-shell receivers, their
unchanged hits and pre-effects RGB, and the changed selected north response.
Real Studio model edits save and reopen the matched, course, wash, bump and
candidate controls through the ordinary linked film path. The actual #120
product still needs source-bound selected/unselected behavior, near/far/grazing
room images, a short moving traverse and owner visual disposition on the
named rendering path. These portable controls do not complete that product
exit. They add no room rendering to this synthetic fixture's native workload.

## Explicit native request and qualification scope

The full v2 feature introduces selected shader and CPU behavior relative to
main. Its current source/operator acceptance does **not claim native
four-session RGB/depth qualification, physical native parity or performance**.
The narrower R3 admission correction preserves the existing shader/renderer
bytes; that compatibility finding is not prior native qualification of the
full feature. The [adopted claim split and dispatch correction](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7579348303)
retain ordinary export, source/program/receiver authentication, conditional
arithmetic and compiled compatibility checks.

Ordinary release-sample `build` and `verify` do not infer a native request
from selecting this fixture. They retain every selected ordinary archive,
the existing source-selected shader/receiver replay on verification, and the
mandatory joint-material proof when selected. The default route logs
`Layered native qualification not requested; no native claim.` An unexpected
layered native envelope fails the exact artifact inventory; it is not silently
accepted as additional evidence.

For a deliberate request of the existing synthetic qualification, pass
`--layered-native` to `tools/ci/release_sample_delivery.py build` and to its
separate `verify` invocation. The exact `layered-solid-material` fixture must
be selected by the authenticated plan; the flag is invalid with `preflight`.
No existing workflow enables the flag. Requested execution retains the
existing collector, four fresh ordinary/depth sequence/fresh sessions,
source/attempt/toolchain/reader identity, tolerances, arm bounds and shared
deadline. Verification keeps ordinary archives and the mandatory joint proof
ahead of the layered verdict. Missing, malformed or stale requested evidence
still rejects; typed failure/no-go remains a failure observation and supplies
no positive native qualification.

The historical first stock native failure (`DeviceRemoved`, exit 51, tick
800 before readback/depth twin) remains failed with unknown cause. It has not
been retried to qualify this source correction. The synthetic raw-depth and
exact native re-entry claims remain unqualified and may be requested when
those precise claims are needed. They are not universal prerequisites for
the actual #120 room image/motion witness. Opaque alpha is never native depth,
and the separately qualified joint-material peer is not a same-artifact
native PASS for this fixture.
