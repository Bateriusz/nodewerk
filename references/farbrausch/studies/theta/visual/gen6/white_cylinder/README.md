# Generation 6: white cylinder at occurrence 98552

This restores one source object in the existing silent 48-beat Generation 6
visual peer ([160,208)). It is not a new clip or a generic rail replacement.
A point-light-corrected peer is the only supported baseline.

The original mesh path is Cylinder 98552 (19 facets, one slice, closed,
centered, one ring), MatLink 99520, both source mesh transforms 101428 and
102980, then Add 103148, animated parent 103360, Add 104272 and outer transform
104612. The 19-sided polar hull and its two cap fans are assembled by the stock
capped-cylinder geometry reader; they become 19 front-facing convex quad
patches and 38 front-facing triangles, with an ordinary nonvisible enclosure.
Converting X handedness is accounted for once. A smooth analytic cylinder is
not the same silhouette. The shape has no texture inputs.

The name **mat.WhiteLit** is misleading here. Its actual original material mask
is 0x05: opaque white depth-writing base plus the caster pass, with no additive
light pass (0x02) and no sampled postlight (0x08). See the [original mask and
pass construction](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L244-L362).
Base flags 0x300 select ordinary z-write/z-read, not double-sided rendering.
The ordinary Common white uses black base, 0.975 emission (plus Common's 0.025
pedestal) and zero specular. All 99 current receivers, including this caster,
remain outside the sole original shadowed point's swept range. The newer
cylinder clears it by >2.393 units. Do not extend that result to future geometry.

Both immutable local SRTs are baked into the original pose, then the three
independent basspound5 and alternating echo2 lanes scale the *translated mesh
about the original root*. The second root transforms its Y by the shared global
pulse. Source tick quantization and clock phase are maintained. The node stays
editable, using positive stock scale and translation tracks, not a row per frame.
Positions and colors are ordinary Common source-stage evidence, not native
reference-image/monitor results or exact historical x87 execution.

With your local original Theta final 1.01 project:

    python -B check_cylinder.py /path/to/Theta-final.k /path/to/point-corrected/orbital_transit.nwgraph

The verifier reopens the actual graph using the ordinary renderer, independently
intersects the original polygonal hull and compares it against old scene depth.
It checks foregrounds, background and the silhouette edge where the smooth
cylinder would incorrectly cover the unchanged background at (902,449), local
tick 880000. Every original presentation tick and the end guard are included
in the transform bound. No sound, production sample or GPU test is involved.
