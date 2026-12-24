# The Generation 8 highway: authored view and white terminal cube

For the existing 64-beat master cue [224,288), the original direct viewport reached through the Generation 8 IPP Select traces cubic campos8b and camrot8b with a separate twice-global-beat rumble affecting pitch only. The stored roll channel remains identically zero. This change reconstructs that complete camera motion and one connected, untextured, opaque white object. It does not reconstruct the highway as a whole, its photographic texture, the other camera's offscreen target or original postprocessing.

The page-14 113692 cube (1×4.375×4.375 source units, centered/faceted, fixed −0.02800000086426735 Z turns, center [5.875,−6.125,633.75]) binds the original mat.White before the scene add/direct view. Original wraparound UV flags don't affect this material, which has no sampled map. A real analytic box field uses the reflected-X 1/16 Common units; its Z rotation therefore reverses sign. An independent slab test compares actual stock sphere-traced depths, including a discriminant where the incorrectly reflected orientation misses entirely. Depth is approximate within the measured receiver tolerance. It is not proof of triangle rasterizer equivalence across the whole silhouette.

The old camera stops at Common z9.77; the original camera reaches about z39.76. Only the existing local scene's necessary Z bound expands. Shader safety thresholds and original source coordinates are not changed. The previous Common near/far, brightness ramps, screen bands, shadow settings and three provisional lights remain unchanged. The cube lies more than 25 world units past the range of every current light, so it cannot change their shadow path for any lit receiver. This is a property of the current scoped graph, not a conclusion for a future larger scene.

Run `python check_highway.py ORIGINAL.k PATH/TO/PRIOR/highway_lattice.nwgraph` with NumPy to check original camera/range ownership, the actual active [0,1] source phase, all presentation ticks and the end guard, stock admission, real source-vs-receiver FHD depths and a matte control. The original source and any photographic material are never copied. Explicit independent source witnesses: [viewport / Select](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp), [cube generation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3112-L3245) and [animation VM](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp).

## Direct viewport light (separate source increment)

The selected direct viewport 116096 consumes Add 115960, not the adjacent
`scene.generation5rt` input of the later Select. Its connected eleven
inputs are meshes, two transformed particle branches, and material hook
115880 (linked to `mat.BWStripesVFBA`). No Scene_Light is submitted by this
branch. The [pinned viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1137-L1172)
adds an ordinary point light when the scene has no light jobs: camera eye,
RGB 120/255, gain 1, range 32 source units, flags 0. The independent camera
track already covers every selected authored tick. Stage its identical
editable position keys as the sole point lamp, at Common radius 2; disable
shadows for this sole unshadowed lamp. The three prior inspection lamps are
not source light jobs. This leaves all geometry, camera and layer bytes,
other study peers and shipping inputs unchanged. It does not reproduce the
source's full material or raster response.

Check the pinned source gate and scene input topology with
`PYTHONPATH=tools python references/farbrausch/studies/theta/visual/gen8/highway_light.py ORIGINAL.k`.
The focused `verify.py` checks that the normal staged master changes only
this one peer relative to `--historical-gen8-light`, the exact old and new
leaf digests, complete position track equality, and reciprocal actual FHD
CPU controls. At local tick 333913, pixel (960,850), RGB changes from
(.1460541,.0663922,.0394383) to (.1352943,.0527648,.0335633) at identical
depth .3383479; pixel (910,720) also changes at identical depth; sky and
matte controls and the white terminal marker are unchanged. This is not a
new linked interval, original image parity or native qualification.

## Eighteen white source plates (separate source increment)

The selected white unit cube is distinct from the white terminal marker:
111928 → SRT 112344 → Mat.White 112768 → multiply 113508 → Add 114776 →
multiply 115660 → scene Add 115960. The source unit cube is centered;
its scale is 16 × 8 × .030000004917383194 with a half Z turn and center
(13.625,11.375,−19.875). The inner multiply translates by (−1,9,0) for
three copies; the outer multiply translates by (0,0,121.67900085449219)
for six copies. Both are ordinary cumulative steps, not random transforms
(see [Mesh_Multiply](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4148)).
The ideal half turn preserves this symmetric solid. For binary32 cumulative
Z translation and individual vertices, the ideal authored coordinates differ
by under 2e−6 Common units in the explicit scalar check; this is not a
bit-exact historical SSE vertex comparison. The 1/16 Common conversion
and X reflection retain 18 distinct editable owner records. Their single
shared finite-patch prototype has exactly six oriented quad faces and
real half-thickness .0009375001536682248: the analytic broadphase cube is
padded but never substituted for the thin actual faces. The white material
is the already-established untextured terminal marker material.

The source check `PYTHONPATH=tools python references/farbrausch/studies/theta/visual/gen8/white_plates.py ORIGINAL.k` independently re-extracts the
pinned operator chain and both repeat counts/steps. The focused check
proves every owner and every corner, exact stock staging and historical
opt-out, and actual FHD CPU depths against the independent axis-slab
intersection. At local tick 50000, pixels (820,487), (817,450), and
(786,509) acquire the genuine white plate at depths 6.4221734, 6.4327410,
and 13.2798990; the prior foreground/sky differs. Pixel (780,460) intersects
only the padded enclosure and must remain unchanged, as do the matte and
terminal-marker controls. No torus, sampled BWRect, photo, particle or
unrelated mesh is substituted here. All other staged peers, timeline, source
light and camera stay unchanged. No native/pixel fidelity claim.

## Six black capped half-torus arches (separate source increment)

The original `mesh.highway1` is 111276 (4 by 4, outer radius 1,
inner .22300000488758087, phase .5, arc .5, flags 2) → smooth angle 111432
→ Transform 111588 → named Store 111780. Load 111852 → Mat.Black 112264
→ Transform 112672 → UV-only 113404 → Add 114776 → multiply 115660 →
scene Add 115960. The source [Mesh_Torus](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3729-L3842)
keeps both caps for a non-closed arc and uses a bottom origin for flag 2.
Five original 4-point rings (20 vertices) supply sixteen side quads and
two cap quads; their finite triangles share a single prototype across all
six actual owners at the original cumulative step. The two source SRTs
are applied before the reflected-X 1/16 Common conversion. No proxy
full torus, omitted caps, widened enclosure or texture is substituted.
`Mat.Black` has no texture input and color0 black; the ordinary Common
material still yields its .025 ambient pedestal rather than original
unlit pixel-exact black. It retains actual authored black material,
geometry and occlusion rather than inventing a replacement texture.

Source and geometry checks: `PYTHONPATH=tools python references/farbrausch/studies/theta/visual/gen8/black_arc.py ORIGINAL.k`, and the focused visual
study checks. The independent mathematical source geometry and direct
ray/triangle comparisons check all vertices, all six owners and actual
FHD pixels. Local tick 100000: (1021,259) sky→source arc at depth 6.7868633,
(949,273) depth 7.0825064, (931,345) depth 6.5601773, and second-copy
(995,305) depth 14.7412038; all return stock RGB .025, not a measured
original frame. Matte retains black at row 25 despite the newly occluding
arc; unrelated sky and terminal marker controls remain unchanged.
The prior plate stage is retained precisely with `--historical-gen8-arc`.
No peer, shipping source or original timing change, native claim or extra
linked duration follows from this increment.
