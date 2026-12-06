# Bounded media in an ordinary film

Use the Common D3D12 production-v1 path of an editable `nw.shader.film` node.
In Studio, open the visual child `.nwgraph`, edit its **production** JSON,
save, reopen the parent film, and preview or export as usual. This is a
renderer option, not an imported image or an effect added to the player
after export. For example:

```json
{
  "step_m": 0.08,
  "volumes": [
    {
      "id": "luminous-dust",
      "kind": "tapered_annulus",
      "center": [0, 0, 0],
      "axis": [0, 1, 0],
      "inner_radius": 0.8,
      "outer_radius": 5,
      "half_height": 0.6,
      "density": 1,
      "absorption": 0.8,
      "emission": [3, 0.9, 0.15],
      "noise": {"frequency": 2, "strength": 0.7, "advection": [0.2, 0, 0]}
    }
  ]
}
```

Put this object under `production.media`. See the [schema](../schemas/nw13-media.v1.json).
Coordinates, radii, half-height and step are in world metres. The axis is
normalized. Zero inner radius makes a center-filled disk. For an annulus
the radial envelope is `4u(1-u)`, with normalized radius `u` across the
ring; for a filled disk it is `1-u²`. In either case the local density
tapers as `density * max(0, radialEnvelope - (height/half_height)²)`.
Two stacked, displaced or tilted disks may genuinely overlap. Each
contributes a nonnegative extinction coefficient and additive linear-HDR
RGB emission proportional to its density; coefficients are summed per
cell rather than layering alpha in object order. Absorption governs
optical depth per metre. Emission may be zero for purely absorbing
material, or absorption zero for optically thin emission without extinction.

Optional two-octave coherent lattice noise modulates the density before
integration. Its deterministic seed comes from the unique authored volume
ID. Frequency is in lattice cells per metre, strength is in [0,1], and the
advection vector is in world metres per second. It shifts a **world-space**
pattern on the bounded visual action clock: freeze and reverse affect its
motion, but do not modify the audio sample cursor. The camera independently
uses presentation time and can move around frozen density.

Each normalized primary ray is analytically intersected with the finite
outer cylinder and axial slab; the inner-cylinder intersection removes
the hole. No density is evaluated outside occupied interval segments.
Boundaries split even overlapping media. Within a segment the integrator
uses evenly spaced midpoint cells no longer than `step_m`. Each cell uses
Beer–Lambert transmittance and emission integrated through its own optical
depth. Work ends at the first **opaque hit distance along that same
jittered ray**, or the clipped
camera far plane on a miss. Ordinary opaque lighting (including reflection
of opaque geometry) is shaded first, then attenuated by the primary
medium. Bloom follows the combined radiance. Opaque depth remains
unchanged. This is not a light-scattering, refraction/lensing, secondary
volumetric reflection or volumetric-shadow algorithm.

The opt-in is supported with ordinary opaque geometry, bloom, tone mapping
and the standard single-EXE whole-film build. Incompatible analytic-surface,
sprite-particle and temporal History paths fail admission rather than
dropping their effects. Missing, empty or zero-contribution media allocate
no extra data or shader code. No new GPU resource, profile, scene resolution,
standalone player specialization or authored count quota is required.
Admission checks binary32 range/step precision, ordered radii, the integer
noise lattice, the existing scene byte budget and worst-pixel work.
Inspect `media_interval_tests`, `media_boundary_tests`, `media_cell_steps`,
`media_density_tests` and `media_scene_bytes` in the authored work report.
Counters include all in-bounds bloom-halo re-shading and primary samples.
They are **conservative counts**, not predicted time or FPS. Many
overlapping, high-frequency, long-path or high-raster layers can still be
expensive. Increase the step, reduce redundant overlap, or profile the
actual work before picking a quality/performance trade-off.

### Numerical limits of a binary32 renderer

The typed scene, CPU intersection and shader use the same binary32
`max_distance`, even when the authored JSON number falls next to a rounding
boundary. For an active volume, the smallest radial width, nonzero hole
radius, and axial half-height must exceed the ray arithmetic's resolution
envelope: `32 × 2⁻²⁴ × (max(abs(center)) + outer_radius + half_height + max_distance)`.
The cylinder extent plus clip distance bounds the origin of any ray that
can actually reach the volume; the extra ulps reserve room for world
subtracts, projections and interval endpoints. This is a conservative
relative condition, not a fixed minimum in metres. For example, a 1e-8 m
half-height centered 2 m down a ray does not yield two distinct binary32
endpoints, irrespective of how much emission compensates for its thickness.
Normalize coordinates, enlarge visible support, or rescale the film
and its clip distance instead of relying on an unresolved slab. This does
not promise bitwise CPU/GPU equivalence at grazing silhouettes.

Admitted radiance must also fit all stock Common intermediates, not
just the final tone-mapped range. Admission charges conservative opaque
lighting/material values, reflection terms, occupied chord emission,
jittered sample sums, the *unnormalized* bloom neighborhood and the
Reinhard exposure/denominator. For example, finite 1e21 radiance can
still overflow an enabled binary32 RGB × luma bloom tap or its sum.
Such settings fail with the responsible stage instead of rendering NaN.
Turning off that bloom removes its bound; representable high-HDR inputs
retain their artistic response. These checks and the no-op elimination
are opt-in only: no legacy, no-media shader bytes change.

### Scaled transport arithmetic

Inside the primary medium, signed radiance uses a binary32 significand
with a separate base-2 exponent. Density shape is independent of authored
peak density; their product, emission and extinction gain the same
representation before weighting by cell length and transmittance. This
retains a normal accumulated contribution even if individual cells
would be below normal, without choosing one scene-scale that could erase
dim colors or a disjoint faint volume. Positive optical depth accumulates
before computing transmittance from its fractional and integral binary
exponents. Therefore subnormal transmittance multiplied by an HDR
background can remain normal. Each cell computes transmittance once for
all three channels.

The signed sum of emitted light and attenuated scene radiance stays wide
through each ray's return, including off-volume samples and the proven
optical tail. Combine all jitter samples in their authored order, then
divide the wide sum by the sample count before narrowing **once**, at the
pixel entering the bloom tile. Only this linear pixel mean is classified
as normal-or-zero binary32, with ties rounded to even at the boundary.
The normalized significand divided by any admitted sample count remains
normal before restoring its exponent. The normal boundary is decided
before that division: compare the integer significand and exponent to
the lower and upper half-ULP midpoints around minimum normal using the
exact integer sample count. Both midpoint ties round to that same
minimum normal value. Values below the lower midpoint always become
positive zero; those in the minimum-normal band preserve the sign. No
approximate quotient can flip that decision. The Common comparison
uses two 32-bit words, not an optional 64-bit shader capability.
A subnormal ray can therefore still
contribute to a normal pixel; a subnormal pixel is not left for later
exposure to amplify. Summation rounds each significand to binary32 in the
same order; it is not an exact real-valued sum. Geometry, density shape
and exp2 remain numerical reference comparisons rather than bitwise
tracing guarantees. Entire rays are not rejected for using small-but-normal
emission. At optical depth 256 the admitted unattenuated whole-ray source
plus opaque background is below `2^125`, while transmittance is less
than `2^-369`; even their entire remaining product is below `2^-244`.
This proven tail permits an early exit, not an artistic opacity cutoff.
The existing NFS1/NFM1 bytes and count/step admissions are unchanged.
Media takes only the ordinary Common path; the analytic-surface DoF chain,
History, particle emitters, optional DLSS/DLAA and optional DXR are not
qualified combinations.

### Postprocess arithmetic

Active opt-in bloom and Reinhard share an explicit binary32 contract
between the CPU oracle and the Common shader. Authored miss RGB, bloom
gain/threshold, and Reinhard exposure/gamma use their exact binary32
bits. Rounded subnormal values and either signed zero become positive
zero. An effective zero gain skips bloom entirely; it cannot evaluate a
large neighborhood and then multiply the result by zero.

The reference rounds each scalar operation to binary32 before testing
the exponent, just as Common does. Three separately rounded products
use the exact bits of the luminance coefficients. The red and green
products are added first, then blue. Common retains this scalar order
without Dot3 contraction or multiply/add fusion. Classification is
applied to linear RGB entering the optics, the luminance products and
sum, excess, tap products, accumulated sums, normalization/gain and the
signed addition back to linear RGB. A GPU preserving denormals cannot
revive a below-range intermediate with an enormous gain or exposure.

Bloom uses the same exact pre-division normal band with the integer
count of in-raster taps. The sum is multiplied by signed gain first
when the gain magnitude is at most one, so an approximate mean cannot
cross the final normal boundary after reduction. This product cannot
overflow the admitted tap sum. Also multiply first when a larger gain
can rescue a small sum that would divide below normal; the clamped
operand is bounded by `count × FLOAT32_MIN_NORMAL`, so even its product
with the largest binary32 gain is at most about `4 × count`.
Otherwise normalize first to avoid overflow; a gain greater than one
cannot reduce that normal mean below normal. Both orders round their
first scalar intermediate to binary32 before the next operation.
Neither order divides the gain itself.

Raw RGB remains signed when tone mapping is off. Reinhard starts from
canonical linear RGB, clamps negative values and canonicalizes exposure
multiplication, `1 + exposed`, division and the final gamma stages. Gamma
uses log2, a rounded multiply by reciprocal gamma and exp2. A zero
Reinhard input returns zero without an invalid logarithm. This
deliberately discards a below-normal signed cancellation **before**
exposure; a nearby representable residual remains visible. Optical
operations agree for identical binary32 inputs. The geometry/lighting
oracle is not bitwise GPU tracing, and log2/exp2 accuracy is still part
of the native RGBA comparison tolerance. Alpha is opaque 1, and depth
does not change. The editable graph retains the original authoring
values. Inactive optics and all existing non-media shader paths remain
unchanged.

The opt-in scene table keeps the usual NFS1 header and indexed tables; v4
ends with a checked finite NFM1 record table. Both package decoders
validate its layout and arithmetic inputs. The release-sample verifier
independently re-lowers and compares the *entire* scene table, including
the media bytes. The neutral [Chromatic Media fixture](../fixtures/release-samples/chromatic-media/README.md)
uses this exact ordinary FHD export lane, with real Windows packaging and
independent Linux verification; the Windows native headless ray-control
job separately compares all four unmodified Common readback channels
against actual CPU RGBA at three ticks with bloom enabled and tone off.
A separate tone-disabled readback must retain negative radiance when
a finite negative bloom gain lowers it below zero. The other headless
frames include high but finite HDR through Reinhard and a thin resolved
slab, with both enabled and canonically disabled bloom. A dark-neighbor
witness also requires a visible halo from a very small normal gain whose
gain/tap-count quotient used to be subnormal. A separate raw readback
with a large gain preserves a visible halo from a normal sum with a
subnormal mean, but must not amplify a neighbor with only subnormal
tap products. A 49-tap case distinguishes an exact below-normal bloom
mean from a visible adjacent normal result. The ordinary source and
the diagnostic of the stock reducer are separate: that diagnostic
checks the precise signed sum, both normalization orders and midpoint
controls without depending on geometric rounding. Other readbacks compare both sides of an exact
one-ULP luminance-threshold change and both an expired signed cancellation
and a normal residual under high exposure. The media transport witnesses
compare the reported dim cell integral, a normal-emission neighbor and
recoverable HDR transmission with the CPU reference. Two additional
jittered renders use identical geometry: two individual rays contribute
to a normal pixel mean under high exposure, while the paired lower-energy
mean becomes exact zero. A separate three-ray case exercises the lower
and normal sides through the ordinary render path; a native diagnostic
feeds exact signed accumulated inputs to the stock reducer to distinguish
a subnormal predecessor from a tie and a normal neighbor independently
of camera and volume geometry. A seven-sample raw case tests mixed-sign color,
including unwetted rays. A same-tick 16-frame native soak on the
two-ray case records all retired dispatches and requires the last
complete raw frame to match the first cold capture. The frozen
physical validation helper includes the small wire-only NFM1 reader, not authoring
code or shaders. Neither test represents live RTX presentation or audio timing.
