# Native c_pre_ab surface pilot

This opt-in film implementation reconstructs the source-derived geometry, coverage, camera and diffuse/flat lighting in the ordinary Nodewerk Common/DXR renderer. It is not a second player. The existing box graph nodes are *conservative BVH envelopes*, not thin approximations of the sheets or the visible CSG geometry. The explicit analytic surface settings own visible geometry. Three centered stacks (32 sheets each), one outward shell, one inward shell. The nearest accepted hit wins after coverage and backface rejection. The same geometry is used in the ordinary GPU BVH and inline ray query traversal and CPU oracle.

The pilot is locally timed from the original 48–64 beat interval; the existing camera data is rebased to tick zero. The source lighting uses point-light linear range attenuation and a directional light with front, middle and back diffuse contributions. The tint interval replaces diffuse color without changing coverage. The singular reciprocal field at its undefined origin is explicitly rejected; original boundary/float and raster behavior remain to be compared. This first reusable surface mode admits primary rays only; it rejects unsupported combinations with solid shadows, reflections, particles, history, multiple samples and effects instead of silently ignoring them.

**Not a complete scene yet:** original SSAO and broad screen-mask Bloom remain to be implemented; the existing bloom is not substituted. The silent procedural clock is intentionally not a reconstruction of music. No original player capture, DXC or RTX result is claimed by this commit. Native CI must build the registered derived graph and both backends. Run the existing native target `nw20.c_pre_ab` and the new portable regression `tests/test_nw13_analytic_surfaces.py`. The user must not accept this as the final scene until the post effects and original comparison are complete.

Reference: Farbrausch fr-062: the cube (2009), chaos, paniq, fiver2, ryg and kb; source-derived production data CC BY-SA 3.0, original reference pinned to 8c8f82c2ae01133370e649bbc05916e7aceecadd. No original media or code imported; no NW-19 commit used.


## Visual post pipeline

The pilot now opts into a normal/depth SSAO pass, normal-aware 7x7 filter,
half-resolution red-channel highlight mask, radial first blur and separable
triangular blur stages, and screen composition. Parameters come from the
pinned source report. The pass order is explicit in the standard package
frame stream; Common and DXR replace only the primary raster. Scratch
allocation is checked independently by both NWP readers. At 1920x1080 the
screen scratch is 37,324,800 bytes, separate from the existing BVH records.
The CPU crop oracle follows the same passes in raster coordinates.

Qualification limits: independent deterministic AO sample directions, full
resolution visible depth rather than the historical separate low-resolution
Z render, explicit scalar UNORM8 blur intermediates, modern pixel centers,
and no claim of historical pixel identity. This is a visual implementation,
not a verified recreation: compare original player frames and inspect
the difference before accepting it. The audio note is silent and supplies
only the existing procedural clock. No legacy code or NW-19 implementation
is imported. DLSS/DLAA guides for analytic surfaces are explicitly rejected.
