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
The other nine chapters now have rebuilt interiors and their own lighting,
rather than nine repetitions of the same slatted wall. Arrival centers on
a cool circular seal; the Leaf gets a copper/cream hatch; the Orchid lounge
has a warm star lamp, curved banquette and tulip pods; Mercury has an analog
communications pedestal; the held room gets a colder clock sculpture; the
escape passes illuminated chevrons; the reversal exposes opposing copper and
chrome panels; then a blue saucer silhouette and an enamel register
totem carry the aftermath and closing. The new geometries are individually
editable in the child scenes. Skin, fabric and surface response share the
new art direction across chapters.

The sequel pass re-cuts the other nine chapters as well: eighteen original
camera setups, with eight new internal cuts. The arrival drops from above
the pressure seal; the Leaf changes viewing axis before the hinge releases;
the Orchid room tracks across both booths, then singles out the guest from
his far flank. The Mercury reply changes angle at its original cue. Still
Life approaches the clock, locks the new profile camera for the hold and
reverse return, then draws off. The Arcade crosses from the stationary
witness to a low moving reveal of the crest; the reversal holds on the
prism, then the lens falls with the heroine. A floor-height glove shot gives
way to a receding blue room. The register follows the guest and leaves him
and the enamel totem at screen right under the original closing titles.

These are new compositions and camera paths, not new actor choreography.
The actor and effect tracks, cue crossings, shoe-contact runner, all chapter
boundaries and approved recording-free score are unchanged. The preserved
hold and reverse use the same presentation-clock plateau in the new camera.
The skin uses layered silhouette and geometric eyelid detail, not skin
subsurface scattering or an imported face. This is not a photoreal cast or
final artistic acceptance.

Period references are technical and compositional, not included assets:
[NASA's Mercury main instrument panel](https://www.nasa.gov/history/diagrams/mercury.html)
for face scales and controls, and the
[Library of Congress Googie survey](https://tile.loc.gov/storage-services/master/pnp/habshaer/md/md2000/md2005/data/md2005data.pdf#page=20)
for space-age silhouettes. All assets are original procedural Nodewerk nodes.
The opening uses the stock section loft for its built-up console shells and
lower eyelid curves, ordinary solid CSG for the instrument face, and authored
camera/object tracks. The current retained-material recipe is attractive for
microvariation but is not assumed to be a drop-in for this solid film lane.
A separate no-shipping feasibility control with a
[solid-surface](../../docs/nw13-procedural-film.md) color-and-bump finish on
static cockpit trim passed the stock source admission. It is not a
skin technique: the present solid-material proof requires a supported
static transform and the patterned route is incompatible with the
optional DXR comparison. That finish is not in this candidate and the
admission check is not hardware evidence. The engine is unchanged.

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

The [paired locale plate](evidence/locale-comparison.png) and
[raw-source receipt](evidence/locale-comparison.json) are historical now:
their newer column documents the set/light pass at `b66ec2c7`, before
this camera pass. Use the [new matched coverage](evidence/recut-comparison.png),
[uncut crest excerpt](evidence/recut-crest.webp), and
[recut receipt](evidence/recut-comparison.json) to judge the camera revisions.
The stills are rendered at the same score sample in each arm. The moving
excerpt uses eleven 80×45 source renders at 5 Hz spanning the unaltered
crest cue, with no interpolation or imported imagery. These are CPU
directional checks, not native frame pacing or full-film review.
`compare_recut.py` reproduces them from the two exact graph folders.

**Future indexed cage option.** NW-58's [indexed cage](https://github.com/Bateriusz/nodewerk/blob/main/docs/nw06-indexed-cage.md)
can author smooth closed outlines with separately controlled normal fans:
a potential basis for smoother jaw, ear or costume geometry in a future
raster candidate. Its closed polygon topology and immutable initialization
buffers lower to grouped raster v5; they are not an editable replacement
for the current SDF head, skin shading, compound animation tracks or
skinning. A raster redesign would need a separate source/pose/lighting
prototype, transition checks and optional ray-path compatibility evaluation.
No NW-58 operator is deployed in this recut.

Open the editable master in Studio or use the unchanged build commands in
[README](README.md). The optional Common/inline-DXR player comparison stays
separate. On supported hardware use the same exported image and exact ticks
63840 and 252000 for both routes. Confirm the adapter and active path,
compare actual frame pixels and only then compare queue timings. No
hardware, Windows playback, whole-film visual acceptance or real-time
performance result is claimed here.
