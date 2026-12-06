# Chromatic Transit

An original 0.25-second editable Common film: one copper sphere, two
overlapping tapered media volumes, and one procedural score. The moving
camera and independently advected amber and indigo density demonstrate
parallax, occlusion, soft thickness and additive / absorbing overlap.
Open `orb.nwgraph` in Studio to edit the ordinary film child, or open
`chromatic-transit.nwgraph` to preview and export the complete sequence.
The score and its endpoint are unchanged from the baseline fixture.

The [CPU reference sheet](evidence/media-reference.png) compares the
identical scene with media off and on at ticks 0, 6,000, and 11,999.
The reference is 96 × 54 for quick reproducibility, not a shipping
resolution. The Windows delivery job compiles an actual FHD EXE with
both authored volumes and checks embedded assets/transport. A separate
Windows headless proof uses the real Common shader on the smaller raster,
with a software adapter allowed, and compares actual sampled radiance to
the CPU reference. A second headless witness measures a resolved thin
slab and high finite HDR through bloom and Reinhard. The FHD child uses
a real decimal rounding-boundary for its maximum ray distance. The Linux
delivery job independently compares the
complete embedded typed scene, including the media payload, with the
editable source. No physical RTX, Present cadence or live audio
measurement is inferred from these checks.

The editable settings and work interpretation are documented in
[Bounded media in an ordinary film](../../../docs/bounded-film-media.md).
