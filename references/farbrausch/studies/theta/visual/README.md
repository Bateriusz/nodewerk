# Theta: visual-only reconstruction study (#410)

This is a non-shipping editable source study, not a second production target.
Its first change restores the black material on the nine tiled city floors
in Generation 9 (event 36, beats **[320,352)**). The stock sample used the
same silver inspection material on the floor, walls and buildings.

From the repository root, stage the existing 13 clips with a silent clock
in a **new** directory; for example, on Windows PowerShell:

    python references/farbrausch/studies/theta/visual/prepare.py "$env:TEMP/theta-410-visual"
    python tools/nodewerkc.py validate "$env:TEMP/theta-410-visual/theta.nwgraph"

Open the generated `theta.nwgraph` in Studio or open the
[standalone Generation 9 scene](generation9.nwgraph) directly. To edit the
floor, change material `black_floor` on object `ground_0` in the `film` node.
The [focused check](verify.py) also runs the stock master validation,
CPU reference crops and timing-wire metadata checks; it does not render or compare sound:
`python references/farbrausch/studies/theta/visual/verify.py`.
The original [production master](../../../../../samples/theta/theta.nwgraph)
and its enrolled inputs remain unchanged.

## Source and observations

Adapted from Farbrausch's [fr-038: theta, final 1.01](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k)
(SHA-256 `abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48`).
The [credits and attribution](../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content)
apply to this adaptation under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).

In the final project the direct viewport chain is 981 → 980 → 978 → 977.
Its city branch 976 → 966 → 958 → 951 loads `mesh.citycomp` (1096 → 1094).
Within it, SetMaterial 1090 (byte 133948) connects floor Cube 1085
(byte 133196, size 64 × 1 × 80) to `mat.Black` (164, byte 17952).
All seven material links are empty; color word 28 is `0xff000000`.
The existing [3 × 3 placement and conversion](../../../../../samples/theta/README.md#generation-9-city-320352)
are unchanged. The other 32 city object records, both Screen ramps, both
129-key camera tracks and the clip bounds remain unchanged.

With the stock FHD CPU film renderer, pixel (960,840) at local tick 83479
(master tick 6761740) changes from RGB (0.06497,0.07479,0.08343) to
(0.025,0.025,0.025). Two later floor samples give the same result; a
plinth pixel and a sky pixel stay unchanged. Zero authored RGB is not a
claim of zero output radiance: Common adds an ambient pedestal of 0.025.
No final-original pixel comparison or native playback acceptance is claimed.

The master keeps the original sample boundaries and two title tracks.
The stock composition format requires an NWAS clock. Its only 24-tick event
has both zero instrument gain and zero velocity; no notes from the original
score or the production marker track are used. This is timing, not music.

## Remaining visual coverage

The [ordinary timeline ledger](../../../../../samples/theta/timeline.json)
lists all 19 intervals to the original 609-beat SoundEnd. The study changes
a material **inside** the existing 352-beat linked prefix. It does not extend
the timeline or claim that 352/609 beats are visually faithful.

* Beats 0–160: opening particles/geometry, Wormhole transitions, camera,
  material and light fidelity still need comparison in the original scenes.
  Counterorbit, Grid Cascade and Tripod already have authored work that this
  study preserves rather than replacing.
* 160–288: original particles and optics are incomplete; the highway's
  photographic plane lacks a cleared source. No substitute image is supplied.
* 288–352: Gen9RT event 50 runs backwards underneath Gen5. Its 256/128
  targets, distinct from the direct Gen9 viewport, are not reconstructed.
  The city still lacks the source tower, bridges, pipes, particles, camera
  modifiers/roll and most materials.
* 352–448: Gen10's image writer and its switched successor require
  reference-backed current/previous target and initialization semantics.
* 448–609: the late receiver, floor, lights, credits and original ending
  are not linked. No frozen texture, invented final frame or black
  padding stands in for these intervals.

There is no full-film visual match, Windows artifact, physical GPU result,
audio reconstruction, or production/qualification-route change in this study.
