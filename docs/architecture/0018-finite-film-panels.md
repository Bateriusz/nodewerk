# Finite front-facing film panels

A finite panel is an opt-in production film surface, not a new CSG, mesh,
or SDF primitive. Set `"analytic_panel": {"axis": "z", "sign": 1}` on a
static scene object referring directly to a positive box recipe. The rectangle
lies through the box's centre at zero local coordinate on the selected
axis; the other two box half extents are its closed lateral limits. The
box thickness is only a candidate-bound proxy. Code using the unchanged
schema without this property keeps the existing solid shading and bytes.

## Admission and execution

- Available in production-v1 without temporal feedback. An opted object
  must be independent, unanimated and world-aligned, with positive
  diagonal scale, a direct box recipe and an opaque linear/repeat masked
  material. It can share a box recipe with other placed instances.
  Rotation, hierarchy, reflected or singular transforms, CSG or Repeat
  geometry, unsupported materials and other profiles are rejected, not
  lowered to the old solid. Masked vendor paths retain their diagnostic
  admission rejection.
- Scene import and Studio save/reopen preserve the property. Common
  and Inline keep their existing candidate pipelines; opted leaves retain
  the original conservative swept bounds, and the same typed panel
  routine is called from both paths. NFS1 and package/runtime resource
  formats do not change.
- A front-facing ray has a strictly negative signed normal component.
  Parallel and coplanar rays have no unique directed crossing. Lateral
  edges are closed and the ray is half open: inclusive begin, exclusive
  end. CPU primary rays pass the original eye and absolute near/far to
  the panel path, retaining the historical shifted origin for other solids.
  Degenerate input and numerically undecidable clip, edge or material
  coverage never become a normal SDF hit. Where simple exact f32 cases
  are not provable, the solver encloses the possible distance and point;
  the mask must accept the complete point enclosure. The surface
  normal is the authored signed axis, independent of proxy thickness.
- The existing closest-hit and uncertainty contracts apply. Exact ties
  retain object-ID order; uncertain competing roots retain the earliest
  possible distance rather than using a midpoint to hide them. An
  acknowledged shadow blocker can still settle occlusion, but the alpha
  failure marker reaches ordinary and bloom output if a possible sooner
  hit remains relevant.
- Admission accounts conservative interval/scalar and mask-source work
  on the existing candidate reach, every ray and sample, the selector
  on ordinary candidates and opted refit leaves, and immutable constants
  against the existing total budget. No larger global limits, bindings or
  framebuffers were introduced.

This capability does not change any authored production, clock, song,
or the historical Cube ray witness. It covers the directed geometry
needed by the original six exterior faces, not the separate animated
repeat cutoff, lighting, sky or optical behavior of the Approach shot.
Local compiler and CPU proof tests do not claim Windows, WARP, or RTX
playback validation for the new opt-in.
