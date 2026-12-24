# Debris • Bridge Particles 01n: the original OPNV deck occurrence

Open `bridge-opnv.nwgraph` in Nodewerk Studio. Three deck strips slide
across the top of the 2:1 frame as the original camera pans over the
street. The deck is stationary: the motion comes from the source
camera. This is a separate, editable opaque study, not a reconstruction
of the particle effect or a master splice.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2), from the [pinned author projects][upstream]
under [CC BY 3.0 Unported][license], with [original release credits][credits].
No original project, shader, bitmap, font, video, executable or soundtrack
is copied into this graph.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/
[multiply]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4156
[center]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4704-L4723

## Event and camera

Both v14 author files, `debris_9241.k` (Git blob
`c325456c7fd64acc471aae210107ad9aaa168f01`) and `debris_9241_c.k`
(`8d1b57b9aa7469464fd70a02102df126871fd39a`), agree on the selected
event, scene records and camera bytes. Bare root 666 reaches
Event **31/7711**, `cam.bridge.particles.01n`, over beats
**[208,224)**. Its authored phase is **[0,1]**, event flags 0,
not the shortened phase of preceding Event 105. The 48-kHz source
window is **[3055421,3290454)** and the child window is
**[0,235033)** with no audio.

Viewport **7702** directly receives **Spline 7686** and scene 7691.
The spline blob is 316 B, SHA-256
`dea144d0cf171741cdf8de289b137d87de249a5d423a4efbecea4564402a0c9a`;
only two keys are active, in Euler mode 0. Eye (94,12.5,−130),
pitch .05 turns and zoom 1 stay fixed while yaw pans from about
−.18 to −.09 turns. Viewport clip planes are .125/4096 in original
units, aperture 2:1. Authored coordinates use
`S(x,y,z)=(-x,y,z)/32`. There is **no** source Shaker. The two
identity layers merely satisfy the ordinary stock optic shape and do
not invent camera shake.

## The selected original bridge

Scene 7691 → 7666 → 8110 → 8100 → 8096 → 8111 → 8101 →
8095 → `s.OPNV` 13525 → 13524 → **13520 → 13517** selects
the bridge placement at **(+54,−.125,−100)** and its preceding
uniform **1.25×** origin-space scale. It loads 32356 → 32341 →
32326 → 32311 → 32679 → 32674 → 32672 → 32668 → 32662 →
32654 → 32642 → 32630 → 32618 → 32601 → 32584 → 32569 →
32550 → Cube **32532**. This is a different original instance
of a shared primitive, with its own camera, by-source placements
and checked visibility, not a reused Direction scene.

32532 has source dimensions 18.75×1×4.75 and center
(−9.375,2.375,0). [Multiply][multiply] 32630 emits three strips
5.625 apart in Z. [Center][center] 32642 centers the whole repeated
Z range; 32668 raises it by 15. The intermediate mapping transforms
32569/32584/32601/32618 change UV0 but not the positions. Applying
13517 before 13520 yields source-world centers with **X 42.28125**,
**Y 21.59375**, and **Z −107.03125 / −100 / −92.96875**, and scales
the physical plate dimensions as well. The material owner is
32514; Common approximates its white/rusty-metal response, not the
original textures or lighting.

8101 also reaches the unshifted finite road store 13497 via 8092.
The study keeps its four 256-unit receivers and does not create an
infinite road plane or invent its texture/stripes. The actual point
**7664** stays at (76,12,−94), color 0xffffe8a0, intensity .625,
range 256 and source caster flag 2. Source ambient **7665** is
0x202838 and informs the Common material emission. Road
ShadowEnable 13496 disables road casting. The miss tint is not an
opaque sky model.

## Controls and exclusions

In the FHD CPU sample, (951,62), (1020,62) and (1227,62) hit the
three strips at the first tick. At the final active tick, (399,62)
hits strip 1 at depth 1.610; removing only that strip reveals strip 2
at 1.716 and leaves an early strip-0 ray intact. Omitting the assembly,
copying the other shot's deck origin, or copying its 1.5× origin
scale clears the selected witness rays. Freezing the camera also
clears the selected late hits. The road control remains unchanged
by deck removal. These are stock CPU witness samples, not original
renderer images or a physical-device result.

The particle actor under 8091, separately executed **Stripes
117/7715** and **Post 127/10453**, other bridge supports, city,
textured sky and material passes are not represented. Stripes
and Post have independent owners over [208,224); neither is replaced
with a fake overlay or the late Glare. The study also does not fill
the earlier held Event 105 or Event 72.

Run `python references/farbrausch/studies/debris/bridge-opnv/check.py`
for stock admission, exact placements, source camera and reciprocal
ray controls, temporary FHD/QHD/UHD whole-film structural linkage,
and Studio edit/Save/reopen/Undo. No DXIL, playback, workflow or master
integration is performed.
