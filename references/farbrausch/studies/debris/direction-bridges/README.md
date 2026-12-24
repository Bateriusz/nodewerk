# Debris • the passing train, bridge decks and two city facades

Open `direction-bridges.nwgraph` in Nodewerk Studio. In this part of the released Debris camera, one bridge runs down the left foreground and a lower bridge crosses independently on the right, with the original nine-unit moving cube above it and the park-group facade covering part of both. The cube still appears above the new silhouette. Eleven moving car bodies pass over the near deck. A brick facade at the left edge obscures parts of the deck and passing train; its masonry window surrounds receive the deck shadow. This editable study reconstructs those selected solids, road tops, cube motion, camera and two lights. It does not reconstruct the complete shot and does not add a cut to the shipping master.

Adapted for Nodewerk from **fr-041: Debris** by Farbrausch, visuals and direction by theunitedstatesofamerica (fiver2), with [original release credits][credits] and the [pinned Debris author projects][upstream]. The source data is licensed [CC BY 3.0 Unported][cc-by-3] by its [upstream directory notice][license]. The graph adapts geometry, transforms, timing and selected material inputs; the renderer and surface finish are changed. This study includes no copy of an original project, bitmap, font, soundtrack, executable, frame or video.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/LICENSE
[cc-by-3]: https://creativecommons.org/licenses/by/3.0/
[center]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4704-L4720

## Original camera and clock

The pinned `debris_9241.k` (Git blob `c325456c7fd64acc471aae210107ad9aaa168f01`) and `debris_9241_c.k` (`8d1b57b9aa7469464fd70a02102df126871fd39a`) agree on the selected source words and root-reachable events. Timeline row 86 runs camera **1159** for **[128,160)**. Viewport 1148 receives scene 1130 and Shaker 1135 acting on 1107. The graph preserves the two eye/Euler/zoom keys (zoom 1.5→1.875), 2:1 aperture, near/far .125/4096 source units and the positive-frequency mode-35 rotational layer. Using 1,687 music samples per eighth beat at 44,100 Hz and a 48 kHz presentation clock, beats 128, 144 and 160 are **1880260, 2115292 and 2350324**. Local active ticks are 0–470063. No audio is included in this child.

The bridge/cube/road branch is 1130 → 1100 → 1058 → 992. With phase `u`, 1058 adds `j=.004999999888 sin(2π·48u)` to X/Y/Z and 1100 adds `k=.010000020266 sin(2π·31u)` to Y. All selected geometry shares these translations, represented by one sampled track on the southwest road tile; their summed Y interpolation error is under .000116 source units. This tile is only the transform parent in the editable graph, not the source owner of either bridge. The four finite upward tops are from 1440 → 13497; they receive light but original ShadowEnable 13496 disables casting. Ambient is 1056; point 1037 casts and point 1064 does not. The original train is a *different* moving subtree (1016), with independent linear motion and no city vibration.

## One mesh subtree, two distinct placed decks

Both place the deck subtree of `o.bridge.b2b.02` 32711 but with different outer transforms. In source coordinates, 967 places it at (4,2.125,1) and rotates by +.25 turn about source Y; Multiply 930 makes two groups along **local** X, 57.75 apart. The lower 965 places it at (−55,−12,−47), without rotation; Multiply 928 makes **four** groups at the same local spacing. They must not be collapsed into one bridge or duplicated with the near bridge's transform.

- Long primitive **32532** is 18.75×1×4.75. Its center is at X −9.375, Y 2.375 before the +15 Y transform 32668. Multiply 32630 produces three 5.625-spaced strips along local Z; Mesh Center 32642 then centers the full Z bounds.
- Short primitive **32344** is 13×1×4.75. Its center is at X −6.5, Y 1.375 before +16 Y at 32469. Multiply 32441 and Mesh Center 32452 supply the same three centered crosswise strips. Along X, 32693 repeats it three times by 13, with 32697 shifting that group by +13.
- [Mesh Center][center] with mask 0 and axis bits 4 subtracts the midpoint of the aggregate Z bounds, not a per-piece offset. Both branches therefore have local strip centers **−5.625, 0, +5.625**. Each strip contains one long and three short flush plates per repeated span. Both primitives' local Y center is 17.375 after the subtree poses. The graph retains two editable shapes, places 24 plates for 967 and 48 for 965, and uses the existing 32514 diffuse metal ingredient. The source transforms marked 5→5 edit UVs, not plate positions; the graph does not reproduce those UVs, surface subdivisions, wear, coincident material passes, beams or the full original bridge mesh. The third, elevated 966 placement is not included.

The other moving object is 981 → 1276 → 1273 → 1267 → 1260 → 1252 → 1245 → 1234 → 1208 → **1196**. Its center before the common shake is (−50+24u, 27+2 sin(2πu), −46). Local 1252 places it at X +.15000000596 turn and Z −.125 turn before the three-axis outer .25u-turn rotation. 1245 rewrites time only for the child; it is not a scale. The nine-unit hull uses the shared diffuse input 8454 and tint 8462, not their legacy shader. The base movement is sampled into 256 intervals; combined worst-case Y interpolation error is under .000267 source units. The direction cube uses 24 units of X travel, not the visibly similar cube in the adjoining visuals scene.

## The Rosen facade meets the near deck

The released city adds 992 → 984 → 1447 → 1446 → 1442 → 1436 → 1432 → 1430 → `s.ROSEN` 14405 → 14404 → 14397 → 14393 → 15230 → **15220**. The brown house is the same original mesh as job 61 in the existing [Tumble study](../../../../../samples/debris-village-study/tumble-source.nwgraph) and its source occurrence map. That is a geometry donor, not the camera or world placement. Occurrence 3415 loads the same 14405 and has exactly the same transform words as 1432. The donor's three outer translations 3455/3442/3427 sum to (−184,0,−43); replacing them with direction 1442's (0,0,−88) yields **(+184,0,−45)** in original coordinates. The inner 1432 half-turn remains. Thus the anchor is (26.5,.125,−62) before the common camera-cut city vibration; the building does not independently move.

The graph shares the real editable exterior: 25 brick sections with material owner 11956, roof 31501, and 400 much smaller opaque masonry pieces from original window bindings 39675/40260/40279 with owner 35365. These are 140 finite faces across 20 prototypes, not a hollow outline painted onto a quad. Original disabled-caster branches 40708/40398/40411 leave the window masonry as a **receiver only**; the 26 shell parts cast. The graph reuses the donor's modern material ingredients, adjusted to the original direction light rig, not exact period brick patterns or glass. It does not import the other Tumble parts, dark or additive window images, grids, shadow sheets, alpha holes or transparent materials. That distinction prevents a correctly placed opaque wall from standing in for the missing whole original building.

## The original passing train

Scene 1130 reaches 1016 → 970 → 946 → 934 → 34152 → 34143 → 34140 separately from the trembling city. Source 1016 adds +500u in Z; 970 applies +.25 turn about source Y at (9.5,22.75,−320). Multiply 946 repeats the same source carriage **eleven** times every +10.375 along its local X *before* that turn. The resulting original-coordinate centers are (9.5,22.75,−320+500u−10.375j) for j from 0 to 10. The graph uses a single moving car part as the common editable parent for those placements; it does not hand-key individual paths or share city motion. Original 34143 disables casting. The selected surfaces still receive the two source lights.

The selected exterior follows 34126 → 33809 → 33798 → 33784 → 33864 to **33656**, a centered 10×3×3 primitive subdivided **3×1×7**. The first three original boxed selections (33658/33661/33665) lift successive roof vertices by .25/.25/.125. The complement at 33675 changes the outer Z profile with a .875 factor, and 33692/33701 reshape the selected top along Y. The result has five source Y levels (−1.5, 1.39, 1.515, 1.64, 1.7025), not a flat replacement. [Mesh_SelectCube][select] interprets source extents as full widths. The subsequent original material assignments operate on faces: an all-vertices predicate assigns a face to a selection, and the two end selectors add faces separately rather than promoting faces whose vertices straddle the two selections.

The stock graph renders **62 original shaped quad cells per car**, partitioned into five editable exterior prototypes by final original material owner: 33677 (4), 33716 (14), 33744 (2), 33659 (21), and 33933 (21). The stock bounding boxes are conservative envelopes, not visible replacements for the exterior. Two selected parts under **one end** of each carriage are original 34020 and 34021 (from 34128 → 34078 → 34071 → 34060 → 34050), offset by the recorded .05 downward shift of their group. Both use the actual source 33933 assignment. Other original trim parts, underside/side assemblies, glass, normals and lettering are missing. The first four diffuse paths use the editable flat 33980 ingredient (128,120,120), and 33933 uses 34086 (144,136,136); identical flat colors do not imply their final historical textures match. UV-only transforms, final texture operations and secondary shaders are not claimed.

[select]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3264-L3275

## The park05 foreground changes the picture

One other original city occurrence is 992 → 984 → 1447 → 1446 → 1441 → 1438 → 16885 → 16883 → 16879 → 16875 → `o.house.park05` 16980. The selected opaque shell follows 16976 → 16969 → 16965 → 16949 → 16934 → 16923 → **16913**. It is an actual 46.5×31×22 one-cell original primitive (not a bounding-box stand-in for an arbitrary mesh). Flag 4 of the original 0xF sets its origin at the bottom, so the editable geometric center is 15.5 above the pose rather than sitting halfway underground. 16934 transforms UV to UV and does not displace vertices. Owner 12269 initially covers the six faces; original selection 16949 at Y 40 with height 68 selects only the top face, so 16965 changes that face to roof owner 31501. Other shadow-sheet material 15706 on the neighboring original branch is not turned into opaque geometry.

Inner 16879 is (−64,0,14) with +.25 turn about source Y; outer 1441 is (−83,.125,0) with +.5 turn. The actual center before city vibration is therefore **(−19,15.625,−14)**, with +.75 turn about source Y. The modern graph shares the same city parent, two exact source surface groups and Tumble's already-edited diffuse ingredients for those material owners. It does not import the source gloss, UV pattern, rooftop details or additional park buildings. The source branch's other surfaces must remain separate, especially depth-read/multiplicative layers.

Including this exact selection changes actual ordering within the existing direction scene. At t0 (1523,248) it covers the moving cube at depths **1.3920 / 2.5069**; at the midpoint (1602,259) depths are **1.3757 / 2.2127**. The first is also confirmed at (1517,255). Omitting only 16879's quarter-turn (keeping the center and 1441) wrongly exposes the cube at both selected pixels. At (1493,526) initially and (1623,603) mid-shot, the shell also covers the lower bridge at unchanged camera/clock. The assembler does not remove any now-occluded geometry: other actual rays still see the cube above the building, the lower bridge below it later, and the train and Rosen on their existing visibility path.

## What the checks prove

All coordinates are FHD, from the stock CPU renderer with the original camera path, before the held original post:

| Local tick / pixel | Study primary | Removing only that branch |
| --- | --- | --- |
| 235032 (293,412) | First car, depth 1.7451 | Near short plate, 2.5636 |
| 376051 (1580,615) | Last car, depth .8315 | Near short plate, 1.2320 |
| 235032 (5,348) | Rosen wall, depth 1.3760 | Third car, 2.3011 |
| 235032 (24,441) | Rosen wall, depth 1.3963 | Near short plate, 2.2279 |
| 0 (175,394) | Rosen wall, depth 1.4413 | Near short plate, 2.4182 |
| 0 (345,386) | Near short plate on the newly centered strip, depth 2.5269 | Road, 7.7224 |
| 0 (1493,526) | Park05 wall, depth 1.4580 | Lower long plate on the centered strip, 3.4659 |
| 235032 (1280,819) | Lower short plate, depth 2.0373 | Road, 2.5443 |
| 235032 (1623,603) | Park05 wall, depth 1.4060 | Lower long plate, 3.1846 |
| 235032 (1425,414) | Park05 wall, depth 1.5035 | Direction cube, 2.5152 |
| 235032 (1453,153) | Exposed direction cube above the wall, depth 2.3245 | Clear |

At tick 0, skipping **only** the two local-Z Center operations reveals road at (345,386) and, when isolating the bridge with park05 turned off in both arms, at (1493,526). In that same right-side counterfactual it adds an incorrect lower plate at (1739,554) (correctly road). The complementary near-edge witness at (17,414) is now covered by the facade in both full-study renders: removing **only** the house exposes the correct clear result, while removing the house and skipping Center exposes the old bogus plate. This is a separate ablation, not a claim that the original frame shows a gap through the wall. It rejects the superficially plausible uncentered [0,5.625,11.25] variant.

At tick 0 (311,670) and the last active tick (107,348) and (124,900), removing only the small masonry pieces reveals deeper brick geometry rather than a transparent window or road. At the first masonry sample (311,670), suppressing only the deck caster still brightens the same pixel without changing depth. At the final masonry sample (124,900), either deck or park05 can now cast: removing only one changes neither depth nor RGB, while removing both cast roles brightens the same surviving masonry. At t0 (961,492), removing **only** park05 casting brightens the same near deck plate and depth. These checks do not infer source-era shadow-volume pixel parity. At tick 0 (11,898), removing the entire building instead exposes the road, not the black/clear background.

Freezing the train alone gives the same plate hits as removing it at the two first/last-car witnesses. At 235032 (349,374) the first car’s roof has depth 1.71377; undoing only the geometric reshaping, keeping the 62 material slots, moves the same roof hit to 1.77605. The last car shows the corresponding depth change .78557→.81760 at (1832,543). Removing only the two short end parts reveals the bridge below them at the midpoint (366,468), (368,479) and late (1912,799). These are independently matched against real scene depth, not merely projected centers of geometry.

With only park05 removed in both arms to see the cube behind the new wall, at tick 267936 (1406,363) hits the cube with and without its outer rotation, but at depths 2.2352 and 2.3414 with different RGB. Stopping both local cube tracks leaves the first sampled ray unchanged but loses the last. With park05 still isolated out, removing just the camera Shaker changes the earlier midpoint cube ray to road. This is not a visible hole through the new building. These are selected output comparisons against actual controlled ablations of this new graph, not video-reference or final-release equivalence.

From the repository root:

```sh
python tools/nodewerkc.py validate references/farbrausch/studies/debris/direction-bridges/direction-bridges.nwgraph
python references/farbrausch/studies/debris/direction-bridges/check.py
```

The check also validates source-space plate spacing, both bridge orientations, source-space transfer of all 426 facade placements against the donor, source-relative placement of the eleven cars and their attached end pieces, original clock bounds, the actual Studio edit/save/reopen/undo route including an edit to park05’s position, and ordinary FHD/QHD/UHD shader generation for this child. The initial/still and removed-branch controls are deliberately separate. No Windows player run, native render, physical-device test or original-image comparison is asserted.

Still missing are the rest of train 1016’s surface and appearance layers, additional beam/bridge surfaces and upper 966, the rest of 1441’s parking group, Rorschach 1443, other city through 1433, the original glass and material behavior, sky 10692, both depth-read screen-blended world-space cards 920/906, and early post 10474/10464 (the only other exported event active over [128,160)). A clear-color hit is not a replacement for the sky. Independently staged geometry is not a substitute for the original depth/alpha and post ordering.

The child already lowers in the ordinary linked renderer at the exact cut length, but the missing world-space cards use source material 1279's screen blend (not alpha-over) with depth test/no write, and the early source post 10474 begins at beat 32 rather than at this camera boundary. Those behaviors must be authored and measured under the original context before claiming correct linked coverage; dropping the post, restarting it at beat 128, or splicing this incomplete composition as-is would change the original. The standalone child is not in the master, production catalog or required CI. No claimed change to linked timing or whole-film visual fidelity.
