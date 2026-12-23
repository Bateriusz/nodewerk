# Debris Event72 final exposure: detached FHD control

This one-tick editable study uses the final presented tick **2,585,356** of
Event72 [160,176), not the exclusive end 2,585,357. It is not a second
master, a retimed first exposure, or the full cropped camera/motion path.
The [pinned author files](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris)
and [credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt)
identify fr-041 Debris by theunitedstatesofamerica (fiver2 / Farbrausch,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). No source
project, music, movie, authored bytecode or texture is redistributed.

The primary .k sets BuzzTiming=1; the corroborating .k verifies structure
only. The integer clock selects relative Q16 beat **1,048,571**, giving
source phase **0.9999955892562866**, `0x3f7fffb6`, inside [.07500000298,1).
The camera uses the actual spline/Mode35 Shaker, zoom and 2:1 aperture;
vertical FOV is **34.2054579381°**. Observe the actual two moving lamp
owners plus stationary 7653. The near-quarter cube uses source affine
axis lengths rather than forcing each axis to unit length: all eight
corner deviations from the evaluated source affine are checked below
1e-6 world units. This is not a bit-identical x87 matrix or original
material/shader claim.

All four finite road receivers preserve their source UVs and real +64q
actor translation (about +1.99999118 world Z). Independent analytic FHD
ray/plane depth agrees with the renderer: pixel (959,995) hits the near
Z repeat at depth 1.907746621, UV (52.2728714,26.7239371). At world
(4.125,1,1) the final downward ray sees repeat `_1_0`, V≈84.000106;
the actual first exposure instead sees `_1_1`, V≈10.199999. No claim is
made that the animated cube is in this frame. Original sky, post, material,
remaining geometry and audio are still excluded, not replaced. The existing
first exposure regenerates byte-for-byte; no previous graph is changed.

```
python -B last_exposure.py --repo "$REPO" --inputs "$K" > /tmp/event72-last.nwgraph
python -B "$REPO/tools/nodewerkc.py" validate event72-last.nwgraph
python -B last_exposure.py --repo "$REPO" --inputs "$K" --check event72-last.nwgraph
```

The checked [receipt](receipt.json) covers stock source admission, three
ordinary FHD source roles and 960 B prepared scratch. This adds **zero**
master ticks. It does not qualify continuously moving finite receivers,
full-shot crop camera/runtime ownership, DXIL, playback or physical RTX.
