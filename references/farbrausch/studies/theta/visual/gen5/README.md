# Generation 5: static BWRect input and the actual target binding

This [editable 1024 × 1024 channels15@4 input](bwrect.image.json) is
`tex.BWRect`, the static second texture used by the last Gen5 material.
It is not the first texture (an original render target), a plate of the
shot, or a new linked layer. No production or time-range change.

## Static texture in the final 1.01 project

Read Store 359 at byte 44500 backwards through Rotate 357 (44324), black
brush 353 (43672), white brush 351 (43472), and Flat 346 (42692) in the
[pinned project][project]. Execute the Flat first: opaque black, two
centered zero-radius glows with half-extents .5 then .45, full alpha,
and the same stored power. The white brush fills the field; the black
brush leaves its white rim. Then apply the original 1.045 × 1.045
centered transform in the unchanged extent, bilinear and wrap, not an
extra glow or repeated transform. The original bitmap implementation
uses a centered [16:16 inverse affine and bilinear addressing][rotate].

The stock editable recipe keeps both brushes, precise stored binary32
fields and one affine. At the tested coordinates it has a bright rim
(8,512), dark at (40,512), dark center (512,512). Removing only the
affine makes (40,512) bright; reversing the brushes makes the center
bright. These are footprint controls away from edge texels, not a
legacy GPU sample or compiled pixel equality claim.

## What the actual material binds

The saved lattice construction contains an earlier MatLink 707 with
mask 1 and material 731 (`mat.rtg5b`, `rt.g5` in slot 0). Selector 716
marks a cube of width 56 on each axis in the centered lattice. **The
last MatLink 717 passes mask 0**, not 1: the source [MatLink][matlink]
calls [CheckMesh][selection] before changing selected faces. Mask 0
resets selection to **all drawable faces**. Consequently the direct
viewport 723, through transform 720 and scene 718, submits **732
(`mat.rtg5c`, target `rt.g5s`) on all drawable lattice faces**.
The selection operand exists, but it does not split the final material
into an inner/outer pair. Both MatLinks store an added mesh pass of 0;
the material itself stores render pass 2.

These are two *declared* materials with identical numeric parameters.
Their [material11 fields][layout] use 0x340 (depth read/write and fog,
framebuffer blending off), wrapped UV0 anisotropic+mips in both slots,
opaque white COLOR0, multiply TEX0, then subtract TEX1. The
[ordered source combiner][combiner] yields raw RGB arithmetic
`(COLOR0 × target_sample) − BWRect_sample` before subsequent output
semantics, not a textured light response and not framebuffer
reverse subtraction. Only the BWRect operand is authored here.

## Which writer is actually live

In [288,320) saved event 5 starts 727 → Select 725. Its first input
at X=4 is Load 722 of `scene.generation9rt`; its second at X=7 is the
direct viewport 723. [Select executes inputs in order][select] under
the [event gates][events]. Stored event 50 on the same half-open interval
arms 991. The live nested order is:

1. Outer RenderTarget 987 sets the 128² `rt.g5s` viewport.
2. Inner RenderTarget 983 then sets the 256² `rt.g5` viewport.
3. Color 982 executes writer viewport 979 in the inner 256² viewport.
4. The Color operation and copies can run only if a real overlay bitmap
   comes back. Under the checked-in [demo-player config][config], the
   [overlay pool has zero slots][pool]. The [sentinel][sentinel] has no
   bitmap and its viewport is the current master. Thus viewport 979
   targets `rt.g5`, [Color skips its transform][color], and the
   [nested copy paths][target] both reach [Copy's early return][copy].
   The previous master viewport is restored; 723 then draws the
   direct lattice and binds the different `rt.g5s` resource.

The other saved `rt.g5` writer 721 is behind event gate 724, on a
different parent arm. No entry in the 105 saved static events arms 724,
and the [same project's rooted trigger check][tail] found no dynamic
trigger in this pinned configuration. This branch is not a second
writer in the direct Gen5 shot.

These are **checked-in source** control-flow findings: no executed copy
to `rt.g5s` was found here, **not** a finding that its allocation
contains black, that an archived executable used this configuration,
or that swapping `rt.g5` into slot 0 would be faithful. Do not initialize,
alias or replace this target from the static image. Binding real contents
requires either authenticated original build/target evidence or a
separately reviewed contract grounded in that evidence.

## Validate independently

From the repository root with the licensed submodule initialized:

```sh
python references/farbrausch/studies/theta/visual/gen5/source_inputs.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --engine references/farbrausch/fr_public/werkkzeug3
```

This checks pinned project and player source bytes, both material links,
event/viewport order and the actual all-face mask, validates the recipe
wire round trip and its 13-stage texture schedule, and checks the two
isolated footprint controls. A temporary copy of the stock v16 Tripod
graph admits exactly this typed texture through **nodewerkc validate**;
its unrelated scene is not a reconstructed Gen5 consumer and is not
rendered. The shipping graph is byte-identical. Use `--write new.json`
to generate a separate editable texture input; the master continues to
use the R11 inspection material and pulse unchanged.

This is credited under the same [CC BY-SA 3.0 terms][license] as the
rest of the Theta study. No original video, sampled target, or bitmap
is included.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[rotate]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L1623-L1680
[matlink]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L470-L495
[selection]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3085-L3109
[layout]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.hpp#L17-L38
[combiner]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.psh#L83-L137
[select]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1589-L1617
[events]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L2632-L2648
[config]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/player_demo/demo_config.hpp#L13-L24
[pool]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.hpp#L18-L24
[sentinel]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L452-L474
[color]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1351-L1393
[target]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1620-L1645
[copy]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L748-L765
[tail]: ../late/README.md#what-the-pinned-demo-player-does-after-beat-592
[license]: ../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content
