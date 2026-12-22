# Theta: the original white Grid 956, isolated from the Gen9 city

Open `white-grid-preview.nwgraph` from the generated study directory. The picture's
editable peer is `gen9-white-grid.nwgraph`: the `film` node has one finite
geometry patch and the ordinary inherited source camera and no audio controls.
A separate single zero-gain/zero-velocity clock supplies silent transport, not
an original or placeholder soundtrack. There is no product or study-master
change.

## Source and playable scope

This is **Grid 956**, not the city's nine black floors, tower, a source image,
or a replacement for the complete linked cue. The pinned CC BY-SA 3.0
[Theta final 1.01 project][project] has Event 36 at [242440,242552), owning beats
[320,352) at original 0→1 phase. Its absolute samples are [6678261,7346087) at
48 kHz. All 792 previously accepted original Gen9 cubic/echo camera keys,
near distance, and framing slopes are reused byte-equivalently as JSON values;
there is no new camera fit or clock reset. The graph plays the same 667826
ticks, with no cropped phase or constant fake camera.

Source adjacency, owner, and channel remain distinct:

| Owner | Byte offset | Meaning |
| --- | ---: | --- |
| 956 | 119504 | Mesh_Grid 0x9d, mode 3, 1×1 cell |
| 963 | 120208 | MatLink 0x96, all faces/pass selector 0, `mat.White` |
| 973 | 121468 | Mesh_Transform 0x88, all faces, scale (8,1,24), rotate identity, translate (−32,2.008,−40) |
| 977→978→980→981 | 121848→121904→123060→124124 | Scene Add → identity Transform → direct Viewport → original Event gate |
| `mat.White` | 18304 | Seven empty links, unanimated, lighting off, SET COLOR0, white `0xffffffff` |

[Mesh_Grid][grid] starts from a ring of four points with radius 1/√2 and
45° phase (±1/2 per coordinate), rotates it to the XZ plane and keeps both
wound faces in this mode. This authoring graph represents the same planar
support in the existing X-reflected /16 chart by one two-sided convex quad
(center [2,0.12549999356269836,−2.5], XZ size [.5,1.5]). No solid box is drawn:
the editable box node is the finite patch's broad-phase enclosure. The
ordinary white material compensates the Common renderer's fixed .025
pedestal, yielding isolated RGB 1 at the measured hits. No texture, imported
color image, tessellated asset, lighting substitute, or baked frame is used.
The quad support is not the historical mesh's bit-exact subpixel geometry,
normal representation, or triangle/depth format.

The generic Common miss color is **editor study background**, not an original
background. The scene omits all other objects/occlusion, the original scene's
gray clear, global aperture masks/fades, and source D3D9 raster bias. Same
camera slopes are retained, but this is an isolated source layer, not a fully
composited Gen9 view or a claim that the layer wins original depth everywhere.
Only CPU rays within the unobscured selected source aperture are asserted.

## Minimal checks

With the licensed submodule initialized in an exact #414 checkout:

```sh
python -IB gen9_white_grid.py /path/to/nodewerk /path/to/theta_final.k /path/to/new-study
python -IB /path/to/nodewerk/tools/nodewerkc.py validate /path/to/new-study/gen9-white-grid.nwgraph
python -IB /path/to/nodewerk/tools/nodewerkc.py validate /path/to/new-study/white-grid-preview.nwgraph
```

The exact parent is `bd79493862efe178a82a7d3c206a35ce7485254b`. Only inherited
stock tools and the listed authoritative inputs are needed. Full closure is
three output files; the package provides these without the source archive.
Normal and optimized generation produced byte-identical peers. Stock CLI
validated both the four-node native-schema source peer and six-node silent
composition; explicit FHD source lowering selected four roles (no DXIL).
The detached CPU hit at local 505000 / FHD (1200,612) is white at view z
2.416030144, while (1500,612) is outside the grid. A single opposite front
winding does not hit; muted white keeps the same depth and produces the .025
pedestal. Other half-open/phase and true-support cases are in `receipt.json`.
No Win/RTX/native or CI claim, no changes to frame history, the original
project or any production pipeline.

Attribution: Farbrausch, `fr-038: theta` final 1.01 (CC BY-SA 3.0), with the
credit details under `samples/theta/README.md`. This study is an adaptation
under the same license.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[grid]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4412-L4503
