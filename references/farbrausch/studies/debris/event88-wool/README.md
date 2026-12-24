# Debris Event 88: actual animated one-sided road surfaces

Bounded source increment from fr-041 Debris by theunitedstatesofamerica/fiver2
and Farbrausch, [pinned visual author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original assets,
music, video, executable or rendered frames redistributed.

Both pinned visual authorities agree on sole Event88 [620,640), canonical
absolute [9107505,9401296), duration 293791 ticks, actual phase 0 →
.675000011920929. Original 1936 → viewport 1929 → Mode35 Shaker 1926
→ spline 1899 has two active Euler/zoom keys. The full stock optic
carrier is 435246 ticks; select local [0,293791), preserving original
phase. All 293791 selected ticks compare to original 16.16 source phase.

Original moving world owner path 1916 → 1915 → 1898 → 1886 → 1861
→ 1852 → 1846 → 2383 → 2381 → 2378 → 2369 → 2363 → 13497.
The actual fixed source yaw -0.05000000074505806 turns and offset
(0,-64,72) precede source VM Z rotation .5*q turns, Z translation
-96*q and outer named cubic XYZ spline `rotbridge`. X/Z channels
are zero; Y has three keys (0,0), (.492177277803421,2.289421558380127),
(1,64), with original nonuniform endpoint slopes as defined in the
[pinned visual spline evaluator](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1562-L1629).
Two original Point lamps 1835/1838 share the same world pose; 1835 is
the selected source caster. Ambient source 1837 and material 24162
give matte Common shading, not source UV textures or original shaders.

The four source upward-facing road surfaces are the same source
grid13465/repetition/center and winding already measured by the
[Credits study](../credits-street/README.md), but source mesh 2369
scales each by 4 and its world owner now animates. Each is a genuine
one-sided finite quad of side 32 Nodewerk units; local plane Y=0,
normal +Y, and actual motion, not four visible thin closed solids.
The tessellated source coplanar surface is represented by its complete
planar extent; original internal grid tessellation and UV/material
response are not claimed. Source Mesh_Grid definition:
[pinned visual mesh operator](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4412-L4495).

**Existing stock operators suffice for this bounded matte geometry.**
The existing `finite_receivers` API correctly rejects tracked world
poses, but `finite_patches` already supports front-sided convex quads
under ordinary packed affine motion. Stock `traceFinitePatchObject`
uses each current-frame `ObjectFrame.pose.inverse`, not a cached
static transform; the ordinary box is an invisible reserve only.
Explicit point-shadow exclusions retain the actual street's source
non-casting policy. No changes to the shared engine or stock admission,
no extension of receiver UV semantics. This is not authorization to
weaken the existing static receiver contract or add arbitrary
per-vertex motion support.

Actual stock CLI validates 4 nodes. Original source phase error
2.428e-6; all-selected-tick motion max rotation error .000437 degrees,
four road center and two lamp errors <= .000421 world units; actual
stock world corners compared independently at start/middle/end
<= .000419 world units. Twelve actual direct front-ray hits,
twelve corresponding back-ray misses, twelve outside-support
controls never hit their selected face; five actual camera ray
positives start/middle/end, all four moving witnesses differ from
frozen motion (two different hit owners and two complete misses).
Studio actual tracked key edit, Undo, save and reopen passed.
Actual stock cropped source link FHD/QHD/UHD emits three roles,
752 B prep scratch and 13 frame operations each, including existing
finite-patch marker. Portable evidence only; no native DXIL, RTX,
displayed-frame, complete original scene or full parity claim.

Not a master splice. Independent source branch 1900→1885→1874
→33101 lowshadow bridge, complex houses, deeper surfaces, original
UV/materials, and other visual layers remain absent. No additional
master beats or whole-film source link are credited yet.

Reproduce with the two authorized visual author projects held locally:
```sh
study=references/farbrausch/studies/debris/event88-wool
python -B "$study/source.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-88.nwgraph
cmp "$study/wool-88.nwgraph" /tmp/scene-88.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-88.nwgraph"
python -B tools/nodewerkc.py validate "$study/wool-88.nwgraph"
```
