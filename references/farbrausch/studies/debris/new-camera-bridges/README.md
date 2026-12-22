# Debris Event 156: New Camera, two original houses and bridge decks

Open `new-camera-bridges.nwgraph` in Nodewerk Studio. This is a silent,
editable, full-duration **opaque subset of one shot**, not a master splice
or a complete reconstruction of this shot. In the 2:1 frame the original
zoom moves the right-hand bridge decks out of the selected rays, while
two Southcentral houses move into the upper part of the frame.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2). [Pinned author sources][upstream],
[release credits][credits] and [CC BY 3.0 Unported][license]. No original
project, image, shader, video, executable or soundtrack is distributed.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/

## Source bindings

Bare root 666 reaches play rows **156/749** `cam.new.01`, **157/10453**
Post and **160/7718** Stripes over original beats **[336,360)**.
Event156's authored phase is [0,1] with flags zero, unlike the preceding
cropped Parkicles. The absolute 48-kHz window **[4935680,5288229)** comes
from the principal `debris_9241.k` (BuzzTiming=1, 196 BPM, 1687 44.1-kHz
samples per eighth); `debris_9241_c.k` agrees on the selected rows,
geometry and spline, not the clock (BuzzTiming=0). This study uses the
stock normalized camera phase over 352549 ticks; measured maximum delta
against integer Buzz is <3.685e−6, not zero.

Viewport **748** owns mode-35 Shaker **747** (pitch amplitude .008,
frequency 8.75) and 136-byte two-key camera spline **745**. The retained
eye is fixed while the original lens grows from 1 to 1.25; the proof
tests independently computed shaken pitch and first/middle/last lens.
The reflected chart maps `(-x,y,z)/32`. The point light **729** is not
at its raw position: source parent **744** translates it by −24 X to
(−80,72,−68.625), preserving its caster flag, intensity, range and
color. Ambient **730** is 0x283840. The road retains the four finite
receivers from 737 → 13497, not an infinite fill overlay.

The original 740 → 726 → 325 → 324 → 320 selects the established
**Southcentral brick and roof primitives** through placements 19214
and 19213, with origins (7,.125,75) and (5,.125,72). We retain six
opaque pieces of the first house and five of the second, rather than
transporting derivative parts of other city objects. The source branch
735 → 724 → 721 → 719 selects six original **bridge deck** solids:
Cube32532, three centered strips × two copies every −122.75 X; scale the
whole repeat by (1.5,1.25,1.25), then translate (+330,−.125,−100).
These are the dimensions of the admitted OPNV donor primitive, but
not its Event31 placement; this shot's instance ordering and scale
come from Event156. Materials are Common opaque approximations.

## Verification and omissions

At FHD (1753,216) and local tick 0 the second bridge copy covers a road
sample (depth 5.9451 vs 8.7104). A different ray (1801,216) hits the
next deck but misses with the Event31 placement. At mid-shot the
source zoom makes (1849,168) hit a strip; holding zoom at 1 misses.
At the final tick, (697,120) hits a second-house wall at 4.6388 instead
of the road at 9.3843. Removing the bridge leaves the house controls
unchanged; removing the houses leaves an independent road sample
unchanged. Restoring the raw unshifted light changes wall RGB at equal
depth. These are stock CPU occlusion controls, not physical frames.

Run `python check.py AUTHOR_DIRECTORY NODEWERK_CHECKOUT` (pinned
`1d8a5c25aeb4808ea37d2a26ee9b5f87eb9be55f` or identical donor bytes).
`derive.py` reproduces the exact graph. The original source projects
are needed for verification, but not to edit or lower the graph.

**Not included:** the other branch of the bridge, the rest of the city,
original textures, mesh particles, independently clocked Post/Stripes,
physical playback or RTX parity. No master/CI/shared files changed.
Events 72/105 and the cropped Train Wreck/Parkicles cameras remain
separate clock boundaries, not skipped pieces of a contiguous master.
