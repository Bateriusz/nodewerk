# After the Rain — draft verification

Run the sample-local proofs with python samples/galloping-horse/proofs_test.py -v. The inspection reads the composed score and the actual linked scenes, checks cut coverage, compares each loaded scene with its linked representation, and samples each listed support interval nine times relative to the moving terrain. Contact intervals cover steady strides. The approach to a cut and the release from a cut ease in and out separately.

The contact calculation assumes the authored flat plane and upright hoof wall. It measures horizontal displacement and centre height. It does not evaluate anatomical plausibility, intersections, or all unlisted intervals. The historical motion verifier and captures in the previous revision describe a different rig.

Render new captures with evidence.py. Full-resolution playback, audio continuity at restart, hardware timing, DXR comparison and owner acceptance remain open.

## CPU previews

| Opening | Gallop | Rain | Last sample |
|---|---|---|---|
| ![Opening](evidence/after-rain-start.png) | ![Gallop](evidence/after-rain-gallop.png) | ![Rain](evidence/after-rain-rain.png) | ![End](evidence/after-rain-end.png) |

At 192 × 108 the first and last sample differ in 29 pixels with a maximum channel difference of 3/255. The sampled ticks are 0, 2304000, 9120000 and 11717631. These are CPU previews rendered with evidence.draw.
