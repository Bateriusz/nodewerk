# The Night Register: atompunk production pass

This revision starts with a new **8.320-second cold open**: a descending
tracking shot sees the launch-light instrument, tactile console and Barbarella
in their own space, then cuts to a moving three-quarter portrait. The cockpit
uses asymmetrically laid-out ceramic enamel, stamped scales, red mechanical
toggles, cream insulation, cool worn metal and an actual moving three-ring
instrument. The curved turquoise instrument face is an opaque procedural
surface, not simulated transmissive glass. The instrument rings and needles
move at the first unaltered score cue; no image is used as scene geometry.

The complete editable film still ends at **10,939,392 samples at 48 kHz
(227.904 s)**, with the original NW-26 score and sample-accurate actions.
The other nine chapters at this stage retain their previous staging and
choreography. Skin, fabric and surface response share the new art direction
across chapters; the hotel counterlight has been rebalanced, not fully
reauthored. This is a staged redesign, not a final photoreal cast or a
complete from-scratch replacement. The skin uses layered silhouette and
geometric eyelid detail, not skin subsurface scattering or an imported face.

Period references are technical and compositional, not included assets:
[NASA's Mercury main instrument panel](https://www.nasa.gov/history/diagrams/mercury.html)
for face scales and controls, and the
[Library of Congress Googie survey](https://tile.loc.gov/storage-services/master/pnp/habshaer/md/md2000/md2005/data/md2005data.pdf#page=20)
for space-age silhouettes. All assets are original procedural Nodewerk nodes.
The opening uses the stock section loft for its built-up console shells and
lower eyelid curves, ordinary solid CSG for the instrument face, and authored
camera/object tracks. The current retained-material recipe is attractive for
microvariation but is not assumed to be a drop-in for this solid film lane.
Neither its scene-family contract nor the engine is modified here.

**Scope of the checked-in evidence.** The new optical plate compares exact
prior and current editable picture at the first film view and the portrait.
The third column is a controlled one-bounce version of the new picture:
its camera, geometry, material, light, clock and sample grid are identical
to the middle column. The difference is optical, not a benchmark, GPU
Common/DXR parity or a photoreal acceptance result. The ordinary release
continues using Common and **zero** reflection bounces in the opening.
The older storyboard, extracts, editing receipt and motion witness are
archival evidence from the prior revision. They must not be interpreted
as renders or a playback receipt for this visual pass.

Reproduce the optical plate using the previous immutable opening source:

```sh
git show ad4a1be72a5859d532b4b36dbf2e7948391604df:samples/in-walks-barbarella/astrolabe.nwgraph > /tmp/astrolabe-prior.nwgraph
python compare_opening.py /tmp/astrolabe-prior.nwgraph astrolabe.nwgraph opening-evidence
```

Open the editable master in Studio or use the unchanged build commands in
[README](README.md). The optional Common/inline-DXR player comparison stays
separate. On supported hardware use the same exported image and exact ticks
63840 and 252000 for both routes. Confirm the adapter and active path,
compare actual frame pixels and only then compare queue timings. No
hardware, Windows playback, whole-film visual acceptance or real-time
performance result is claimed here.
