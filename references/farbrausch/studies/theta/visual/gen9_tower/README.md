# Gen9: animated checker tower (isolated editable layer)

Open [gen9-tower-inspection.nwgraph](gen9-tower-inspection.nwgraph) in Nodewerk
Studio. It is an **inspection view of an original layer**, not the complete
Event 36 city and not a new master cue. The original, unrelated white grid
on the ground is not the tower.

The pinned [Theta 1.01 project][k] feeds its page-15 cube at (55,5) through
MatLink, TransformEx (UV0 to UV0), Transform, animated SceneTransform, then
the scene Add at (12,10), root transform, direct viewport 980 and Show 981.
Event 36 gates exactly [320,352). In source units the bottom-origin box is
12 × 256 × 28, placed at (−32,2,−40); its wrapped side charts are scaled by
⅛. We divide model and camera coordinates by 16 in the Nodewerk scene;
because the original primitive's flag 8 also scales UV with dimensions,
the subsequent UV-only transform must compensate by 16, not shrink the
texture along with the mesh. The 24 corner mappings retain the separate
chart origins on all six faces ([original cube construction][cube]).

The material names the **static** texture `tex.BWChecker`: 512 × 512 black,
then two white GlowRect brushes at source centers (0.75,0.75) and
(0.249…,0.249…). No frame capture, tiling bitmap, external asset or feedback
image stands in for them. The 9-node animated model expression is the base
translation plus a Y-only term, `32 × towerstomp(frac(GlobalBeat / 8))`;
the source spline has four keys, played four times. The stock affine clock
uses the real cue-origin remainder. It evaluates a local 16:16 phase rather
than first rounding the absolute beat to binary32. Across 1,372 checked
ticks including both sides of spline knots/wraps the maximum observed Y
difference is 0.00006164 normalized units, not a byte-identity claim.

**What the inspection camera does.** It takes the source direct camera and
120/255 camera-position headlight at local tick **525120** (including its
camera pulse). It keeps them fixed so the tower's model animation can be
inspected in place. The stock v6 receiver uses its 1/16 near plane, unshadowed
headlight, fixed generic material policy and neutral grade; the second required
light has zero gain. It does **not** reproduce moving source lights/camera,
exact material/shading, other city objects, source bands/fades or their
occlusion. It isn't a substitute for the original Gen9RT offscreen pass.
The existing master retains all its own motion and layers, and is untouched:
joint checker + camera-following light + full screen-layer rendering remains
a separately reviewed renderer integration. There is no new time coverage.

From the repo root, after initializing the licensed reference source:

    D=references/farbrausch/studies/theta/visual/gen9_tower
    python "$D/tower.py" references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k
    python tools/nodewerkc.py validate "$D/gen9-tower-inspection.nwgraph"

The first command rebuilds the graph from the pinned project, checks the exact
stored graph, all 24 position/UV corners and stock construction of 12 triangles.
It checks actual sampled tower motion, including near seams, and lowers the
FHD graph to 62 stock shader roles (source only). Analytic rays through the
stock face UVs put pixel (960,520) on white and (960,440) on black, both within
headlight range at tick 525120; the first turns black when its source brush is
omitted. A raised tower at tick 156522 no longer intersects that ray; disabling
its vertical animation restores the hit. These are geometric/brush controls,
**not framebuffer readings**, a full FHD encode, DXIL or physical RTX evidence.

Attribution and [CC BY-SA 3.0 source terms](../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).

[k]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[cube]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3137-L3222
