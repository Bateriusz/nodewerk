# Smooth closed sections in an ordinary film

`nw.geom.section_loft@1.0.0` is an opt-in solid geometry leaf, not a new renderer, mesh or material system. Stack closed elliptical sections on local Y to sculpt a volume with a smoothly changing center and two independent radii. Use the same materials, parented transform, CSG, light, shadow and film export as any other solid. Examples include a bent ceramic vessel, crested helmet shell and fitted costume panel. The previous solid operators keep their existing behavior.

## Authoring

```text
node vessel_sections nw.geom.section_loft@1.0.0 frequency=initialization residency=logical
  param sections "[[-0.8,-0.16,0,0.35,0.29],[0.1,0.025,0.08,0.70,0.53],[0.8,0.17,-0.04,0.26,0.23]]"
```

A station is `[y, center_x, center_z, radius_x, radius_z]`, in local units. Station order is increasing Y. The periodic parameter runs from positive X toward positive Z, with point `(cx + rx cos θ, y, cz + rz sin θ)`; correspondence across sections is by the same angle. The ends are flat disks. At their circular/elliptical rims the cap normal and side normal are deliberately distinct. Along a side there is neither a duplicated angular seam nor a switch of flat triangle normals.

**What the operator does not cover:** arbitrary closed polygons, a zero-radius pinch, branched or self-intersecting contours, a twist of the section frame, arbitrary meshes and skinning. Compose solids or rotate/scale the resulting leaf using ordinary operators where appropriate.

The scalar center/radius curves are cubic Bézier pieces. At an interior station a scalar tangent is zero when adjacent secants have opposite signs (or either is zero), otherwise the same sign times the smaller secant magnitude. The two end tangents are zero. The two adjacent segments store the same float32 metric derivative at a shared knot. The evaluator selects the nearer endpoint and computes a local Hermite displacement. It subtracts the station center from the sample before combining that displacement, instead of rounding absolute Bézier handles at a translated origin. Monotonicity keeps each component within its endpoint range. The CPU evaluator and compiler use the same float32 source stations/control values, segment-selection rule and interpolation. At least two finite distinct float32 stations and positive, representable radii (minimum `1e-6`) are required. Malformed rows, unknown parameters, nonfinite values, collapsed/subnormal intervals and unrepresentable extents fail closed. There is no preset artistic station count: actual buffer, evaluation and compilable-source costs still apply.

## Conservative marching and broad phase

For the selected height, evaluate the **true planar signed distance to its ellipse**, not a normalized field saturating at the smallest radius elsewhere in the sculpture. A positive point farther than the hit epsilon from its current section therefore cannot become a hit just because a different section is thin.

For a major/minor radius pair `a ≥ b` and absolute sample coordinates `x,z`, the nearest point is `(a·u,b·v)`. For non-axis samples bracket the positive root of `u²+v²=1`, using `u=a·x/(μ+(a−b)(a+b))` and `v=b·z/μ`. Starting bracket: `[max(b·z,a·x−(a−b)(a+b)),a·x+b·z]`. Geometric bisection prevents tiny minor-axis coordinates from losing their useful bracket; arithmetic bisection finishes near the root (at most 28 rounds). Circles and points on the axes have closed-form limits. Caps contribute `max(firstY−y,y−lastY)`. This is not a claim of exact 3D distance on a sloping side. Every planar cross-section distance is 1-Lipschitz in XZ; moving the slice by dy can move its boundary at most `(|center′|+max(|rx′|,|rz′|))·|dy|`. The existing marcher divides by the resulting conservative three-dimensional derivative bound. Positive sublevels stay within the authored center/radius extrema expanded by their level.

On profiles using the new leaf, Common's normal stencil uses actual representable, symmetric neighbors when a nominal offset rounds back to the hit coordinate. This avoids a zero gradient at large but legal translated local origins without changing the configured hit epsilon or invalidating historical shader bytecode. The result remains bounded by the resolution of representable local coordinates, as with any float32 renderer.

## Reproduce the control

The [editable vessel graph](../fixtures/section_loft/vessel.nwgraph) has two different camera positions, a polished curved body, a visible planar cap and an off-center taper. Run from repository root:

```powershell
python tools/section_loft_proof.py build/section-loft --dxc (Get-Command dxc.exe).Source
```

Use a new destination. The proof uses the existing Signal fixture solely for its short reusable parent/audio clock. It edits **one radius**, saves/reopens the child with Studio, and exports intact, edited and restored graph packages with both Studio and the ordinary CLI. The selected Windows CI arm (which additionally supplies the source plan and stock D3D12 Studio readback host) independently exports the restored graph as a generic EXE, checks its embedded package against the standalone NWP, and runs its native asset and transport checks. It writes the EXE, source-bound NWP, complete frames, and `receipt.json`; these checks do not substitute for physical RTX timing.

For optional geometric inspection, install NumPy, Pillow and SciPy and run `python tools/section_loft_witness.py build/loft-views`. The two left columns below show the actual reference image and pixel-center silhouette overlap; the other two are the stock renderer's gradient normals and independently rasterized planar triangle normals. Gray indicates mask agreement, orange only the loft, blue only the triangle control. No comparison surface or texture is an input to the film.

![Two camera views: shaded body, mask overlap, smooth normals and flat control normals](section-loft/two-views.png)

At 160×90 the 1,340-triangle control overlapped 99.77% and 99.10% of the union of visible pixels in the two views. The median angular difference from the flat triangle normals was 3.15° and 2.97° (p95 8.17° and 7.73°). A stock CSG construction using the same section stations and successively fitted oriented finite boxes took 6,539 recipe nodes; the new leaf takes one. For **60 station-surface field probes**, the median of three single-process CPU trials was about 1.21 s for that stock approximation versus 0.00031 s for the evaluated profile on the authoring computer. These are interpreter-level field samples, not film frame times, a general CSG lower bound or RTX performance results.

The hosted proof additionally drives a stock headless D3D12 PackagePlayer on the NWP extracted from the delivered EXE. The complete RGBA32F outputs from ticks 0 and 7200 travel in the same attempt-sealed archive. A separate Linux job checks every alpha and color for validity, re-lowers the exact tracked film/score and compares 117 source-reference pixels at each original 1920×1080 camera. The same host also renders independently regenerated ordinary graph variants: a thin taper both along and across its narrow side, and a translated profile with a large local origin viewed near its curved front. Their exact NWP packages and original nine central readback samples per view are checked again against the source in the independent Linux job. Neither the software-adapter test nor the CPU reference measures physical RTX performance.
