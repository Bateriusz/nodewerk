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
depth; no arbitrary transparency early-out is used. Work ends at the
first **opaque hit distance along that same jittered ray**, or the clipped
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

The opt-in scene table keeps the usual NFS1 header and indexed tables; v4
ends with a checked finite NFM1 record table. Both package decoders
validate its layout and arithmetic inputs. The release-sample verifier
independently re-lowers and compares the *entire* scene table, including
the media bytes. The neutral [Chromatic Transit fixture](../fixtures/release-samples/chromatic-transit/README.md)
uses this exact ordinary FHD export lane, with real Windows packaging and
independent Linux verification; the Windows native headless ray-control
job separately verifies actual Common radiance at three ticks against the
CPU renderer. Neither test represents live RTX presentation or audio
timing.
