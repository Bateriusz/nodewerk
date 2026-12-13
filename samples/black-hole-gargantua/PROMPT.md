# Reauthoring brief: Gargantua and Endurance

The new visual target is the silhouette language of the *Interstellar*
black hole: a horizontal hot disk, a strong far image folding above the
shadow, a dimmer band below, and a wide faint outer disk. Keep the shadow
dark and legible, with almost-white warm highlights and restrained orange
rather than a uniformly saturated torus. Distinct near, far, underside and
oblique cameras must keep the same world axis credible. The approved
NW-25 soundtrack and its exact sample length are not part of the visual
rewrite.

The key ship views must show the characteristic open, twelve-module
Endurance wheel, docking spine and intervening trusses; mere concentric
metallic rings fail the silhouette. Rotation around the wheel and
changing world-space distance should account for visible variation,
never animated scale. Use original procedural modelling, lighting and
camera design; no captured movie frames, soundtrack, meshes, decals,
logos or production assets are deliverable inputs.

## Stocks used and limits

- [James, von Tunzelmann, Franklin and Thorne, 2015](https://doi.org/10.1088/0264-9381/32/6/065001),
  especially the film examples, is the optical reference. Its DNGR traces
  bundles in Kerr spacetime. The stock [bounded-media path](../../docs/bounded-film-media.md)
  integrates emission and absorption on straight primary rays. The
  camera-following, layered CSG images approximate the **appearance** and
  conceal that missing behavior; they cannot predict null geodesics,
  Doppler shifts, magnification, caustics or deflected star positions.
- Section loft shapes the axial hub and exhaust nozzles; repeated fins
  and twelve parented modules express separate hull and radiator materials
  using shared editable geometry recipes. Accepted linked-film shot and
  parent-transform mechanisms express rollout and camera movement without
  a dedicated spacecraft operator.
- The prototype avoids a custom renderer, timing changes, imported footage,
  and a speculative engine patch. Real gravitational lensing would require
  a reusable, independently reviewed primary-ray or source-image operator,
  not a switch to optional geometric DXR. Nothing here changes the SDK’s
  Common/DXR contract.
