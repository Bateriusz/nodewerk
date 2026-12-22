# Candytron Global44: varying-extent RGB source recipe

The released [blau_raum_fx5 callback][cut] renders this branch only in
**[280,344)** beats / **[6,108,953,7,505,285)** master ticks. The existing
[Global44 moving-room graph](../blau-raum-fx5-room/) has the true late
ADD (Label 9 / Spline 95), then MUL (Label 40 / Spline 94). This editable
recipe reconstructs the original RGB operations **before** those draws.
It does not replace them, add any cues, or carry a font, audio, image or
actor. This is input to the existing CPU reference interpreter, not a
Nodewerk render graph or a qualified GPU/native/linked implementation.

The [resolved source][scene] keeps two reads of viewport `_temp0062`:
the unmodified main image and the branch. Seven separate RGB8 stores:

1. Subtract black while sampling 1024² to the 256² pool. Black subtraction
   is not a reason to skip the lattice transition.
2. Blur8 horizontal and then vertical using source-texel offsets
   −2.5/−0.5/+1.5/+3.5, gain codes 64 and 66.
3. Three square ChaosBlur stages in order, radius ±27/32, ±54/32 and
   ±108/32 **input** texels, all gain code 74. The first input is 256² and
   output is 128×64; the next two stages stay 128×64. First UV offset is
   ±27/8192 on both axes, not ±27/4096 and ±27/2048.
4. Subtract RGB (39,255,37) on the 128×64 source while writing 256², with
   logical gain code 672 (4 × 168).
5. Smooth-add to the unchanged root (outside the seven stores). The
   original 0xBA alpha is not the RGB interpolation factor.

The pinned [GenThree runtime][states] defines color, paired stores and the
release-intro pool table. The different Global42 subtract colors are not
a valid substitute. Before the late screen draws, the existing VEP1 CPU
test on an asymmetric synthetic input gives **(255,48,176)** in FHD
at (726,197), versus **(147,48,138)** with Global42 colors or
**(255,48,174)** when the first square uses destination offsets. The actual
logical scratch reservation is 589,824 bytes and the terminal producer is
generation 6. This is an equation check in a detached CPU interpreter,
not original-scene pixels, an ordinary graphics path, release or timing
proof.

```sh
python check.py /path/to/candytron_final_064.csl /path/to/genfx.cpp
```

`--emit` regenerates `global44.vep.json`. Both source files must be the
versions pinned by the checker. Source processing uses executable
VEP1 only from the repository; no external executable, output package,
workflow or device was launched.

[cut]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4377-L4388
[scene]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2803-L2836
[states]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genfx.cpp
Original Farbrausch Candytron project data, [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). No originals are embedded.
