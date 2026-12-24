# Original Gen10b Crashzoom visual-control study

This source-only study pins the actual direct and 1024 writer visual effect
controls; it does not add a renderer effect or a timeline segment. The
original visual project is read locally and never redistributed. No audio
or soundtrack material is used. The existing editable master is unchanged.

The direct viewport143744 and writer viewport144464 share Add143532 and
identical camera VMs but use target size selectors3 and1, respectively.
Crashzoom145860 and146272 have identical nine-op visual VMs and saved
operands (size5, steps3). Zoom and amplify independently reference the same
authored linear `g10crashzoom` spline; center XY comes from nonuniform cubic
`g10czpos`. Exact connected operator edges, VM operands, source
project pin, and visual spline keys are validated. The first final-window
tick is 9349566: nested Select147108 rewrites the Event49 local phase to
`.95+.05*frac(B)`; actual zoom is about1.76738 rather than the incorrect
1.0 from raw event-local phase. The preceding tick is about2.00247.
Both original parent records are format13, runtime Select0, Flags0 (not
serialized) and explicitly 0/1 interval. The child canal gate resets and
restores its own variables; its corrected pose is separate from this
parent viewport/effect phase. The proof no longer relies on prior child
NOTIME or editor-line interpretations.

The original [effect implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp)
uses three ordered stages, each four progressively zoomed rectangles around
the actual center. The first two stages use amplify1, the last the authored
zoom; alpha is the clamped integer `amplify*64`. The source Blend4x path
uses two ordered quad draws, the second additive, with filtered/clamped
sampling and intermediate quantization. It is not a generic collapsed
64-tap blur. This study verifies visual operand and rectangle arithmetic,
not image sampling, precision, blending or displayed pixels.

The [source pool configuration](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.hpp)
matters: the default player `GENOVER_RTSIZES=0` path provides a screen
sentinel with no Bitmap and Blend4x returns without the effect. The tool
configuration has four size classes and three slots per class; size5
inherits the source size, so each pass needs distinct source and destination
color slots. Conditional logical two-slot color demand is 4,194,304 bytes
for the direct 1024x512 class, and 1,048,576 bytes for the final 512x256
class, exclusive of depth, target copies, or multisampling. This is not a
historical executable configuration assertion, a whole-scene memory bound,
or proof that any prior attachment alias is defined. The prior actual
history initialization, historical display cadence and runtime remain held.

Run from the repository root:

```
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/crashzoom/source_effect.py /path/to/authorized/theta-final.k
```

The receipt is reproduced from the pinned visual source, including all
688,695 integer source-clock center controls against independent Hermite
polynomials and seven explicit boundary probes against double closed-form
rectangle coordinates. No pixels, player binaries, new timeline duration,
public runtime operator or shared engine edits are produced.
