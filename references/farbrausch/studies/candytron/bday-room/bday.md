# Candytron • bday room

Open `bday.nwgraph` as a standalone editable Common child. The master links a sample-local copy after Water, at beats [232, 245.375), master ticks [5061704, 5353516). Each cut is ceil(ceil(beat × 20045) × 160 / 147). Only the 291812-tick duration is authoritative here. The static affine clock uses a 14-beat integer envelope.

Adapted from [Farbrausch and contributors, Candytron](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl), [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).

- Lines 1877–1892 define the inward box, transform and label 3 of `walk_scene_room`. Lines 2295–2298 and 2324–2327 wrap it in the room and common parents and define the fixed viewport. Preserve signed Q16 scene rotations in turns and camera angles in radians.
- The unscaled room exceeds the Common v1 ±128 position domain. Halve the first scene scale and every stage translation. Also halve eye position, clip distances, light position and range. Double only the camera-position UV scale. This preserves projective ratios and the intended glyph coordinates. The camera-normal texture uses its original scale.
- The two passes reuse the editable Bunt adaptation of the same `rotate_mat` (1454–1489), including its substitute 030 contours. The point at the local origin (2290–2294) follows the common translation. The other two lights and specular response are absent.
- This is a static layer at the initial label-3 scale. The v1 box path has two subdivision levels instead of the source three. Spline 39 animates Y, while the v1 track controls X. Leave the scale fixed until the correct channel is available. The fixed key-3 actor, extruded star, animated channels 39–43, FX chain, and final additive overlay remain open. No authored fallback actor, substitute score, or master splice is included in this standalone reference.
