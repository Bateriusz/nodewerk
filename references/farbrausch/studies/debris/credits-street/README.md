# Debris • credits camera, street and moving cube

Open `credits-street.nwgraph` in Studio. The upper edge of the two-to-one picture cuts through the rotating cube; its visible portion moves left as the lens tightens. The five original houses in the Monkeyspider block appear at two distinct placements, with overlapping walls and narrow views down to the road. This is an editable component of the original credits scene, **not** a replacement for the complete shot. The master still cuts from beat 48 to 784.

## Source and clock

Adapted from [Farbrausch, fr-041: Debris](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris) ([credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). The release author project is `debris_9241.k`, Git blob `c325456c7fd64acc471aae210107ad9aaa168f01`. The companion `debris_9241_c.k` agrees on the selected branches. Credits, source operator numbers, and adaptations refer to this revision.

The full child runs event 55 (`cam.code.05`, lane 1) from beats [32,64). It opens at the source time of that event, not at the start of the demo. To inspect the missing [48,64) passage, seek to **child tick 235033**. Its last sample is child tick 470064. The original boundary at beat 64 *excludes* 470065; event 52 replaces this camera there. With 1687 source samples per eighth beat, the first presentation tick for beat b is ceil(b × 8 × 1687 × 48000 / 44100). On the original 48 kHz timeline the three cuts are 470065, 705098 and 940130. A future link for the second half must use `local_start=235033`, length 235032. Starting it at child zero repeats the first half, which overlaps a distinct clothes camera. This child adds no audio or soundtrack.

## What is actually drawn

- **Camera:** 1155 → Viewport 1139 → Shaker 1133 → Spline 1104. Only two keys are active (the blob has extra capacity). They carry the source Euler turns, eye and zoom 1 → 1.125. The stock `layered_zoom` optic evaluates mode 35: local Perlin, (0.02,0.02,0) radians of amplitude and (4.75,4.75,0) frequency. There is no separate event for 1133; it inherits the active camera time. A zero-amplitude second stage is the identity required by the existing two-stage optic contract, not another original shake. The 2:1 aperture, clip planes and coordinates share chart S(x,y,z) = (−(x+174), y−3, z−42)/32. The source horizontal lens and full event domain survive the chart change.
- **Street:** Viewport 1139 → SceneAdd 1117 → Load 1072 → Store 255 → SceneAdd 253 → Load 246 → `o.street.00` 13497. Grid 13465 is rotated/scaled by 13472, repeated by 13479/13492 at spacing 256 and centered by 13495. The four finite, upward-facing receivers have centers (±128,0,±128) and 256-unit sides. Operator 13471 sets source UV-stage scale 96 and translation vector (+3,0,−5); the chart uses the existing finite receiver convention with UV endpoints (99,0)→(3,96). ShadowEnable 13496 disables street casting. This is **not** the translated bridge instance under 3822; its reassigned material 3542 does not belong to this shot. Source owner 24162 uses concrete detail/stripes and secondary maps. Here it uses neutral diffuse gray in place of those textures; there are no painted road markings.
- **Moving cube:** Input 1069 of SceneAdd 1117 loads 1328. The 12-unit centered Cube 1259 (12 subdivisions per axis, flags 11) is converted by 1266; 1275 assigns 8462. Its six planar faces are represented by a stock box. 1286 adds 0.04000000283 turns of fixed local roll. Parent 1294 rotates all three axes by 0.25u turns and moves vertically by 2 sin(2πu); 1304 adds +24u to Z; 1313 places the result at (−138,52,60), where u is event time. The authoring track preserves linear rotation and Z motion and samples the original sine into 64 linear segments (maximum vertical interpolation error below 0.00242 source units). 1282 writes 0.75u into the child variable, not a scale change of the cube. Material 8462 and flat texture 8454 supply the cool tint (0xffa8b8c0 and 0xff404040); the editable Common material approximates their lighting, not their legacy shader or shadow-volume pixels.
- **Light:** Input 1074 translates the 1038 scene by (−24,0,0). Point 995 therefore sits at (−176,64,14), has source color 0xffffe0a0, intensity 2.25, range 128 and shadow flag 2. Ambient owner 994 supplies 0x203038. Ambient is translated into per-material emission; the point uses the ordinary Common model. The stock miss/background takes the viewport clear tint as input; its gradient is not the original sky or an exact clear-color reproduction.

### Two original instances of the Monkeyspider block’s fourth building

The camera input is 1072 → `s.debris.01` 255. Scene 253 → Transform 249 → Store 325 → Transform 317 reaches `s.monkeyspider2` 18082 and SceneAdd 18076. **Both** transforms 18057 and 18056 load the same `s.central.monkeyspider` 18532. Within it, 18506 places `o.house.ms04` 18531; 18522 resolves the structural mesh 18647. The scene does not borrow placements from the later Tumble/Hund cameras.

The graph shares ten original box shapes between the two occurrences: seven distinct exterior wall runs (18539–18545), two thin roof slabs (18537/18538), and the rooftop volume (18576). Source Cube flags 15 put the local origin at the bottom, so the center is half a scaled height above its authored translation. These are rendered building elements, not a single proxy box or six invented outline faces. Their source `TransformEx` records 18620/18618/18619 operate on UV0 (5→5); they do not scale or translate the positions. The nearer house is placed at source (−141,0.125,32); the farther at approximately (−84.99,0.25,114.875) with a 0.5-turn Y rotation and (1,1.125,0.875) scale. The axis-reflected chart retains that half-turn as −180 degrees.

Material links 18602, 18598 and 18603 own the walls (12141), roof (31580) and rooftop structure (12050), respectively. The three editable material records preserve the authored white diffuse inputs, **not** the complete textured outcome. Both wall variants actually sample the brick graph 12042, and the roof samples the different concrete path 31575. The visible geometry does not pretend to include these maps, bump/specular lighting, the coincident secondary material assembly 18633, unassigned part 18617, or the windows and details under 18523/18526. The source selects noncasting or casting per material/pass; the selected material owners here have the source shadow bit enabled. Common uses its own point-shadow model.

### The other four houses in the same block

Both original group instances also contain these four distinct houses. The
editable graph adds **70 wall/roof placements from 23 additional source box
definitions**. Together with ms04 above, that is 90 structural placements
across the ten building occurrences, not ten texture-complete buildings.

| House store | Structural root | House transform in group | Wall/roof pieces per copy | Material owners |
| --- | --- | --- | ---: | --- |
| ms01 18292 | 18244 | 18504 | 5 | 12269, 31501 |
| ms02 18912 | 18879 | 18505 | 11 | 12256, 31512 |
| ms03 18752 | 18747 | 18507 | 9 | 12050, 31501 |
| ms05 18318 | 18294 | 18503 | 10 | 12051, 31512, 31501 |

The original mesh Multiply emits the input *before* applying its next SRT:
for example 18159 makes four perpendicular wall runs out of two base Cube
sources and a half-turn step. Center computes a single bounding box over
all emitted vertices, then subtracts the midpoint on the selected axes;
ms02 uses this after the repeats, not on each wall separately. UV-only
TransformEx records leave positions unchanged. Both group transforms,
including the scaled half-turn, compose *after* the individual houses’
quarter-turns. These local positions, sizes, material assignments, repeats
and parent transforms agree in the two author documents (117 selected
records). Source routines: [Multiply](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4156)
and [Center](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4704-L4723).
As on ms04 the adapted Common material keeps the white diffuse and the
source caster selection, not the missing brick/roof textures or secondary
material passes. Windows and trim are not represented by these boxes.

At FHD, removing just ms01 south at (1015,375) exposes its farther neighbor;
removing ms02 north at (295,460) exposes the background; removing ms05
south at (925,555) exposes ms01. Each changes actual color and depth at
child ticks 235033, 352549 and 470064. The previously authored near ms04
wall is still visible at (1145,510), but the earlier view through to its
far copy at (995,735) is now blocked by ms05. The cube is visible on the
first picture row at x=743, 652 and 632 respectively. Its old final
witness x=553 is now behind the authentic northern ms02 wall: remove this
placement alone and the cube reappears there. The street is visible at
(1116,988), (228,996) and (24,1012) respectively. These are reconstruction
witnesses, not original captures; no visibility is asserted for every
house at every sample.

Run `python tools/nodewerkc.py validate references/farbrausch/studies/debris/credits-street/credits-street.nwgraph` from the repository root.
Run `python references/farbrausch/studies/debris/credits-street/check.py` for the CPU hits, timing and individual-occluder controls, three-profile
linked shader preparation and Studio edit/save/reopen/Undo. Frozen cube,
held event time and the advancing wrong event phase all miss the three
positive cube pixels.

## Why this is not in the master yet

The rest of the city, these buildings’ texture/window layers, public transit, sky, and the moving credits cards with their materials are missing. The Tron card is a *world-space, UV-selected part* of a composite Arial/GDI atlas (1269, 1279, 1270; text inputs include 1221/1232), transformed by 1051 and displaced by 1093 along Z by −1.5u. Material 1279’s base flags are 0x5200: depth test without depth write (0x0200) and **screen blending** (0x5000: destination + source − destination × source), not alpha-over. See [the original material constants](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.hpp#L26-L39). A font painted at a fixed screen point or an opaque colored quad would misrepresent its motion, color blending and occlusion. Concurrent base/shot scripts 80/107 and post 10474 remain open; event 113 / 10452 is disabled. Neither this standalone child nor a technical link probe changes the shipping duration. No original-frame comparison, Windows playback or physical-device result is claimed here.
