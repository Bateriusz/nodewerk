# Smooth closed sections in an ordinary film

`nw.geom.section_loft@1.0.0` is an opt-in solid geometry leaf, not a new renderer, mesh or material system. Stack closed elliptical sections on local Y to sculpt a volume with a smoothly changing center and two independent radii. Use the same materials, parented transform, CSG, light, shadow and film export as any other solid. Examples include a bent ceramic vessel, crested helmet shell and fitted costume panel. The previous solid operators keep their existing behavior.

## Authoring

```text
node vessel_sections nw.geom.section_loft@1.0.0 frequency=initialization residency=logical
  param sections "[[-0.8,-0.16,0,0.35,0.29],[0.1,0.025,0.08,0.70,0.53],[0.8,0.17,-0.04,0.26,0.23]]"
```

A station is `[y, center_x, center_z, radius_x, radius_z]`, in local units. Station order is increasing Y. The periodic parameter runs from positive X toward positive Z, with point `(cx + rx cos θ, y, cz + rz sin θ)`; correspondence across sections is by the same angle. The ends are flat disks. At their circular/elliptical rims the cap normal and side normal are deliberately distinct. Along a side there is neither a duplicated angular seam nor a switch of flat triangle normals.

**What the operator does not cover:** arbitrary closed polygons, a zero-radius pinch, branched or self-intersecting contours, a twist of the section frame, arbitrary meshes and skinning. Compose solids or rotate/scale the resulting leaf using ordinary operators where appropriate.

The scalar center/radius curves are cubic Bézier pieces. At an interior station a scalar tangent is zero when adjacent secants have opposite signs (or either is zero), otherwise the same sign times the smaller secant magnitude. The two end tangents are zero. Shared slopes and monotone control points yield continuous first derivatives up to float32 control rounding and keep each component within its endpoint range. The CPU evaluator and compiler use the same float32 source stations/control values, segment-selection rule and interpolation. At least two finite distinct float32 stations and positive, representable radii (minimum `1e-6`) are required. Malformed rows, unknown parameters, nonfinite values, collapsed/subnormal intervals and unrepresentable extents fail closed. There is no preset artistic station count: actual buffer, evaluation and compilable-source costs still apply.

## Conservative marching and broad phase

Write `v = (x-cx, z-cz)`, `q = |v / (rx,rz)|`, with componentwise division. Let `m` and `M` be the smallest and largest authored radius anywhere. The signed field is the maximum of:

- `m (q−1) / max(1,q)` (the ellipse);
- `|v|−M` (an exterior radial bound to avoid a saturated field at infinity);
- `first_y−y` and `y−last_y` (caps).

This is a signed field, not a claim of exact Euclidean distance inside an eccentric loft. It is zero on precisely the capped surface. The radial bound is nonpositive inside every section. For the normalized ellipse term its horizontal gradient magnitude is at most one. By differentiating the inside/outside branches, the axial derivative magnitude is bounded by `|center'| + max(|rx'|,|rz'|)`; the outside branch divides by `q²`. A cubic's derivative is a convex combination of three control-difference vectors. Their maximum yields a conservative gradient bound, including the radial bound and caps; the existing marcher divides by that bound, not by an assumption of unit SDF slope.

For nonnegative level `h`, horizontal extents are bounded by the maximum axis radius divided by `(1−h/m)` when `h<m`, and always bounded by `M+h`, measured from the range of centers. Axial extent expands by `h`. Thus CSG smoothing, displacement and transformed broad-phase bounds cannot clip the positive sublevel. Surface normals use the existing Common gradient sampler on this smooth field: there is no separate per-demo normal branch or new on-wire resource.

The compiler emits a balanced interval lookup and one four-component cubic evaluation at a hit query. Each extra station contributes distinct coefficients; graph resource accounting charges the coefficient storage and evaluation cost. A geometric broad-phase hint such as inline DXR does **not** substitute for evaluating this same field or prove an RTX speed advantage.

## Reproduce the control

The [editable vessel graph](../fixtures/section_loft/vessel.nwgraph) has two different camera positions, a polished curved body, a visible planar cap and an off-center taper. Run from repository root:

```powershell
python tools/section_loft_proof.py build/section-loft --windows --dxc (Get-Command dxc.exe).Source
```

Use a new destination. The proof uses the existing Signal fixture solely for its short reusable parent/audio clock. It edits **one radius**, saves/reopens the child with Studio, and exports intact, edited and restored graph packages with both Studio and the ordinary CLI. The Windows arm independently exports the restored graph as a generic EXE, checks its embedded package against the standalone NWP, and runs its native asset and transport checks. It writes the EXE, NWP and `receipt.json`; these checks do not substitute for physical rendering or timing.

For optional geometric inspection, install NumPy, Pillow and SciPy and run `python tools/section_loft_witness.py build/loft-views`. The two left columns below show the actual reference image and pixel-center silhouette overlap; the other two are the stock renderer's gradient normals and independently rasterized planar triangle normals. Gray indicates mask agreement, orange only the loft, blue only the triangle control. No comparison surface or texture is an input to the film.

![Two camera views: shaded body, mask overlap, smooth normals and flat control normals](section-loft/two-views.png)

At 160×90 the 1,340-triangle control overlapped 99.74% and 98.90% of the union of visible pixels in the two views. The median angular difference from the flat triangle normals was 3.17° and 2.98° (p95 8.25° and 7.77°). A stock CSG construction using the same section stations and successively fitted oriented finite boxes took 6,539 recipe nodes; the new leaf takes one. For **60 station-surface field probes**, the median of three single-process CPU trials was about 1.47 s for that stock approximation versus 0.00028 s for the evaluated profile on the authoring computer. These are interpreter-level field samples, not film frame times, a general CSG lower bound or RTX performance results.
