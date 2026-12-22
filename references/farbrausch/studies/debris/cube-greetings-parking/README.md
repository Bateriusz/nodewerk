# Debris • Cube 01n: parking concrete and paired columns

Open `cube-greetings-parking.nwgraph` in Nodewerk Studio. The original
camera widens over the road and reveals a low garage slab and two rows
of slender columns. This is a separate editable study of selected
source geometry, not a reconstruction of the animated greeting or a
master splice. It does not fill the preceding [160,176) camera.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2), from the [pinned author projects][upstream]
under [CC BY 3.0 Unported][license], with [original release credits][credits].
No original project, shader, bitmap, font, video, executable or soundtrack
is copied into this graph.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/
[multiply]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4156
[ambient]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/engine.cpp#L3973-L3979

## Independent source camera

Both v14 authors' files, `debris_9241.k` (Git blob
`c325456c7fd64acc471aae210107ad9aaa168f01`) and `debris_9241_c.k`
(`8d1b57b9aa7469464fd70a02102df126871fd39a`), agree on the selected
event, camera and scene records. The bare root 666 reaches
Event **37/8432**, `cam.cube.01n`, over beats **[176,192)**.
The source window is **[2585357,2820389)** at 48 kHz. The child uses
**[0,235032)**, independent of Event 72's different phase and camera.
The Event 37 interval words are exactly (0,1, flags 0); there is no
nonzero initial semantic phase to import from another event.

Viewport **8424** reads scene **8412** and **Shaker 8413 → Spline 8396**.
The camera blob is 244 bytes (SHA-256
`4d0a6d5e1d07eb875a4a4ae991b817bd47e65e9328af1c6ce628e070297086c5`);
it contains four active keys in Euler mode 0, not the extra storage
record. The source eye stays (−85,1.625,−17) while pitch changes and
the lens widens from 1.5 to 1. Stock layered zoom retains the
four Hermite key values, 2:1 aperture, .125/4096 source near/far,
and local mode-35 Perlin rotation with amplitudes .011/.007 radians
and frequencies 9.125/10.75. Its required second stage is an identity,
not another source shake. Scene coordinates use
`S(x,y,z)=(-x,y,z)/32`.

The only other enabled event from the same root in this window is
**126/10452 → 10448 → 10444 → 10441**, `e.ipp.01`, with its own
**[160,208)** clock. The study does not implement that post, reset
its clock, or substitute the late Glare. Script rows 79/148 do not
belong to this root closure.

## Source geometry actually used

- **Garage slab and columns.** Scene 8412 → 8402 → 8626 → 8621 →
  **8614** → 8610 → 16827 → 16824 → 16822 → 16885 → 16883 → **16876**
  → 16871 → 29579 → 29576 → 29574 → **29570**. Within the garage,
  29561 → 29545 → 29527 → 29505 selects the opaque roof material
  31501 on Cube **29482** (47×6×43.625 source units). 29527 modifies
  UV0, not geometry; the source Cube origin is at the bottom, so
  the world center after 16876 and the 8614 half-turn is **(25,3,−14)**.
  The coincident shadow-material surface 29546 is not authored again.
- **Two rows of columns.** 29570 → 29559 → 29543 → 29521 → 29497 →
  29478 → 29457 selects opaque brick 37354 on the bottom-origin,
  .5×23.5×.75 Cube **29438**. The first pair is at source Z ±7,
  the result of one instance followed by a half-turn. The second
  [Multiply][multiply] emits eight copies of both rows at X step 5.5;
  Center 29559 removes the combined X midpoint 19.25. After the same
  16876 and 8614 transforms, the two rows have world Z **−21/−7**,
  center Y **11.75** and X **5.75 through 44.25**. All 16 selected
  opaque columns are editable. The coincident 29461/29443 material
  layer uses a separate blend and is omitted rather than replaced
  with duplicate opaque shape. No universal visibility claim is
  made for all 16 columns.
- **Street and light.** Input 8393 leads to the unshifted finite
  road store 13497. Four originating grid receivers retain the
  256-unit square dimensions and positions without texture/stripes.
  Static point 8381 and the three active scene points under 8615 retain their
  source center, color, range and intensity; the sibling points
  8544/8545 receive 8585's (0,12,6) translation before the common
  8615 yaw and placement. Only 8381/8566 are caster lights and the
  road is a noncaster. Only ambient 8382 (0x203038) contributes to Common emission. In both pinned author files
  [WerkPage::Connect1](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L5132-L5165)
  resolves bypassed leaf operators 8557, 8567 and 8616 to no input. They supply neither point light nor ambient.
  The roof, brick and road materials retain opaque responses but
  do not reproduce the original maps, shader or shadow-volume pixels.

Unmodeled: most garage details (including the thin roof arrays),
other parking/building geometry, the 8615 animated explosive scene,
sky, and post. The viewport miss tint is not an original sky model.

## Reproducible checks

At FHD local tick 0, (1336,306) hits a column in row 0 and
(1116,342) hits one in row 1 above the garage. At local tick 47006,
removing only column `parking_29438_0_7` reveals the deeper neighboring
`parking_29438_0_6` at (1204,450). Removing only the garage reveals
column `parking_29438_1_7` at local tick 0 (1116,558), while the
upper-column witness stays unchanged. Dropping the outer half-turn
loses these witnesses or incorrectly moves the garage depth
from about 2.741 to 1.524 at local tick 47006. Freezing the camera
makes the final garage witness hit the road instead. The unchanged
road control is independent of slab and column presence.

Run `python references/farbrausch/studies/debris/cube-greetings-parking/check.py`
for stock admission, exact pose/scene/clip and first-hit checks,
temporary FHD/QHD/UHD whole-film structural linkage, and Studio
edit/Save/reopen/Undo. This does not compile DXIL, play the demo,
compare against the legacy renderer, or change the master.
