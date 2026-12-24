# Debris — source events, implemented ranges and remaining visual work

## What the master actually contains

The editable [master study](../../../../samples/debris-village-study/README.md)
contains 35 silent cuts (11,986,654 presentation ticks). Selected visual
layers cover 816 of 1,425 source beats: **[0,192), [208,240), [336,360), [536,640),
[784,1248)**. This measures time on the original timeline, not picture
fidelity. It is not a full demo. The previous 34 cuts remain unchanged
apart from the later presentation-time shift. Omitted ranges are cut out,
not padded. Beat 1424–1425 has no selected event in the schedule below;
do not fabricate or silently extend a shot there.

| Source beats | Production state / next work | Relevant shared dependency |
|---|---|---|
| 0–160 | Linked clothing, credits/street, camera and structural subsets. Restore omitted world cards, moving cube, original materials and concurrent early post. | Original post owner 10474 and genuine motion; do not transplant later Glare. |
| 160–176 | Event72 has first/last and exact CZ4 CPU controls plus a distinct ordinary-stock full source-window candidate with measured normalized-phase residual and actual moving cube/roads/lights. Linked selected progressive stock visual range; exact historical source/CPU controls remain unchanged. | See [actual stock candidate](event72-stock/README.md); source UV/material/sky/Post126 and exact original integer phase remain separate from this progressive stock representation. |
| 176–192 | Event37 garage/columns integrated; greeting, remaining geometry and post unresolved. | Source overlay 126 remains independent. |
| 192–272 | Cube, bridge-particle/stripes, crossing, then train wreck and swarm. Establish which independently scheduled effects own each frame. | Event31 [208,224) links actual partial opaque deck/road/camera, 20 exact closed metal joint owners and three actual supports. Event99 [224,240) links the previously approved 50-object Brown House/perimeter/side-shell/road source leaf. Entire [192,208) remains absent; central 1,500 configured true mesh-instance actor, rails, Stripes117, Post127 and the separate Event99 Post134 remain major independent omissions. Historical detached Post134 evidence stays intact, not approximated by late Glare. |
| 272–464 | Parkicles, stripes, wool and pipe passages; Event156 [336,360) links independently reviewed selected opaque original bridge decks, houses, finite road and source camera/light. Post157 and Stripes160, remaining bridge/city, particles, original materials/sky are omitted. Other events require per-event geometry, motion, camera and post. | Gray/normal post and script roots have their own time ranges. |
| 464–496 | Tower/bridge with independent early post. | Distinct camera and concurrent owner 10474. |
| 496–536 | Event81: one authentic town exposure; continuous camera and full scene not integrated. | Preserve original nine knots and animated direct lighting; coordinate the tracked affine-gain/shared-reader work with #252. |
| 536–560 | Event82: original six-key camera, finite road, selected houses, eight stepped-facade pieces at 5743, 22 opaque walls/roofs/border pieces at 5742, and 35 opaque MS01/MS02/MS03/MS05 placements in the cluster at 5726. Linked selected opaque source layers; MS02 exact closed opaque group with four X-centered pairs; the earlier wall camera witness remains scoped to the prior leaf. MS02 windows are not linked. No replacement sky. | Finish remaining town and material response. [Actual sky inputs and separate renderer requirement](event82-town/README.md#exact-sky-and-clouds-separate-renderer-requirement-not-included); then check in-context montage. No engine change for this step. |
| 560–576 | Event83 linked original seven-key first-half camera, 47 selected opaque and finite road placements. | Distinct outer source cluster placement; remaining town, sunflare, sky, noise and original material response still unrepresented. |
| 576–600 | Event115 linked moving house, 16 posts, original 36 tower panels plus 96 distinct additional original tower panels, four genuine one-sided moving road quads (hidden in sampled source view), two source lights. | Source additive Grid/sky, deeper geometry and original material response remain. |
| 600–620 | Event87 linked six-key Mode35 camera, 24 original rotating/rising opaque objects, four genuine one-sided moving road patches, 39 actual static tilted bridge components and two moving source lights. | Original carrier crop phase 0.1→1; alternate scene, particles, deeper bridge and original texture/material response unrepresented. |
| 620–640 | Event88 linked original cropped Mode35 camera, four actual moving finite road patches, two moving source lights, thirteen opaque static bridge components, thirty original rotating tower panels and one hundred genuine low-house components (including 48 nonorthogonal second-repeat parts). | Existing stock finite patches retains actual one-sided motion, and nested rotate/positive scale retains actual second-repeat affine geometry; rails/glass, bent bridge meshes and original R2T UV/material response omitted. |
| 640–784 | Paired mover roots and gray/stripes, tower Event27 with concurrent 132, then LA particles and post. Event27's two towers alone do not qualify it for insertion. | Independent script/IPP and particle ownership required. |
| 784–1248 | Linked village, breakout, greetings, parking, fade, Hund, retained facade and two bridge cuts. Continue unrepresented materials and original camera/post layers. | See master README's cut-level proof; actual connected footage is not visual acceptance. |
| 1248–1425 | Sunset in [1248,1312), long descent/effects through 1408, fade until 1424, tail to verify. | Reuse joint #317/#333 source recovery; no second geometry implementation. |

## Ordered scheduler inventory

Both SHA-pinned v14 author files independently give the same **95** rows below;
[Event82 source reader](event82-town/event82.py) authenticates the input file
blobs. Selection is membership of the row root in the active graph rooted at
666, excluding disabled rows, without treating parallel effects as new cuts.
Absolute musical beat bounds are half-open. The principal author file alone
defines the Buzz tick clock. `root` and `direct children` are source node IDs;
hex values are the actual immediate-child opcodes, **not an implementation
claim for every descendant**. No music, original binary, or footage is included.

| Source beats | Row | Root | Original name | Direct children (node:opcode) |
|---|---:|---:|---|---|
| [0,1) | 80 | 663 | `fadeout` | 610:0xe9 |
| [0,32) | 49 | 1158 | `cam.debris.01` | 1147:0xf0 |
| [32,64) | 55 | 1155 | `cam.code.05` | 1139:0xf0 |
| [32,160) | 128 | 10474 | `e.ipp.01nn` | 10469:0xf0 |
| [64,96) | 52 | 1153 | `cam.visuals.02` | 1141:0xf0 |
| [96,128) | 57 | 1156 | `cam.sound.07` | 1145:0xf0 |
| [128,160) | 86 | 1159 | `cam.direction.01` | 1148:0xf0 |
| [160,176) | 72 | 7713 | `cam.cube.01` | 7704:0xf0 |
| [160,208) | 126 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [176,192) | 37 | 8432 | `cam.cube.01n` | 8424:0xf0 |
| [192,208) | 105 | 8430 | `cam.cube.01nn` | 8422:0xf0 |
| [208,224) | 31 | 7711 | `cam.bridge.particles.01n` | 7702:0xf0 |
| [208,224) | 117 | 7715 | `e.stripes.01` | 7698:0xf0 |
| [208,224) | 127 | 10453 | `e.ipp.01n` | 10449:0xf0 |
| [224,240) | 99 | 7339 | `cam.crossing.01` | 7335:0xf0 |
| [224,240) | 134 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [240,255) | 112 | 1651 | `e.cube.01` | 1648:0x01 |
| [240,272) | 110 | 1689 | `cam.train.wreck.01` | 1687:0xf0 |
| [240,272) | 118 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [254,272) | 114 | 1650 | `e.sworme.01` | 1649:0x01 |
| [272,304) | 95 | 7261 | `cam.parkicles.01` | 7257:0xf0 |
| [272,304) | 129 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [304,312) | 96 | 7262 | `cam.parkicles.01n` | 7258:0xf0 |
| [304,312) | 120 | 10468 | `e.ipp.grey` | 10466:0xf0 |
| [304,312) | 122 | 7255 | `e.stripes.01n` | 7248:0xf0 |
| [312,336) | 97 | 7261 | `cam.parkicles.01` | 7257:0xf0 |
| [336,360) | 156 | 749 | `cam.new.01` | 748:0xf0 |
| [336,360) | 157 | 10453 | `e.ipp.01n` | 10449:0xf0 |
| [336,360) | 160 | 7718 | `e.stripes.01nn` | 7708:0xf0 |
| [360,384) | 108 | 1941 | `cam.wool.05` | 1934:0xf0 |
| [360,384) | 130 | 10474 | `e.ipp.01nn` | 10469:0xf0 |
| [384,408) | 51 | 8828 | `cam.pipeinit.01` | 8823:0xf0 |
| [408,416) | 71 | 4063 | `cam.indie.pipes.07` | 4054:0xf0 |
| [408,464) | 135 | 10493 | `e.ipp.01nnn` | 10486:0xf0 |
| [416,428) | 48 | 4058 | `cam.indie.pipes.02` | 4049:0xf0 |
| [428,444) | 36 | 4057 | `cam.indie.pipes.01` | 4048:0xf0 |
| [444,456) | 66 | 4061 | `cam.indie.pipes.05` | 4052:0xf0 |
| [456,464) | 73 | 4062 | `cam.indie.pipes.06` | 4053:0xf0 |
| [464,496) | 89 | 7213 | `cam.tower.bridge.01` | 7211:0xf0 |
| [464,496) | 136 | 10474 | `e.ipp.01nn` | 10469:0xf0 |
| [496,536) | 81 | 5459 | `cam.noise.01` | 5450:0xf0 |
| [536,560) | 82 | 5460 | `cam.noise.01n` | 5451:0xf0 |
| [560,576) | 83 | 5461 | `cam.noise.01nn` | 5452:0xf0 |
| [576,600) | 115 | 2496 | `cam.wooler.01` | 2494:0xf0 |
| [600,620) | 87 | 1940 | `cam.wool.03` | 1933:0xf0 |
| [620,640) | 88 | 1936 | `cam.wool.04` | 1929:0xf0 |
| [640,664) | 67 | 4682 | `cam.mover.02` | 4673:0xf0 |
| [640,664) | 106 | 4686 | `cam.mover.02n` | 4677:0xf0 |
| [664,680) | 70 | 4684 | `cam.mover.00` | 4675:0xf0 |
| [664,680) | 123 | 10468 | `e.ipp.grey` | 10466:0xf0 |
| [664,680) | 124 | 7255 | `e.stripes.01n` | 7248:0xf0 |
| [680,704) | 27 | 7214 | `cam.tower.towers.01` | 7212:0xf0 |
| [680,704) | 132 | 10474 | `e.ipp.01nn` | 10469:0xf0 |
| [704,784) | 98 | 7714 | `cam.LA.particles.01n` | 7699:0xf0 |
| [704,784) | 153 | 10502 | `e.ipp.01nnnnn` | 10499:0xf0 |
| [784,800) | 77 | 5143 | `cam.village.01` | 5139:0xf0 |
| [800,816) | 84 | 5144 | `cam.village.03` | 5141:0xf0 |
| [816,832) | 85 | 5145 | `cam.village.04` | 5138:0xf0 |
| [832,848) | 104 | 9415 | `cam.breakout.asd.00` | 9405:0xf0 |
| [832,848) | 137 | 10501 | `e.ipp.01nnnn` | 10498:0xf0 |
| [848,880) | 30 | 9419 | `cam.breakout.asd.01` | 9409:0xf0 |
| [848,880) | 138 | 10502 | `e.ipp.01nnnnn` | 10499:0xf0 |
| [880,896) | 53 | 9422 | `cam.greet.06` | 9412:0xf0 |
| [880,896) | 143 | 10481 | `e.ipp.02nn` | 10479:0xf0 |
| [896,912) | 102 | 9417 | `cam.greet.02` | 9407:0xf0 |
| [896,912) | 144 | 10481 | `e.ipp.02nn` | 10479:0xf0 |
| [912,928) | 103 | 9420 | `cam.greet.03` | 9410:0xf0 |
| [912,928) | 142 | 10481 | `e.ipp.02nn` | 10479:0xf0 |
| [928,944) | 24 | 1820 | `cam.parking.01` | 1818:0xf0 |
| [928,944) | 145 | 10514 | `e.ipp.02n` | 10512:0xf0 |
| [944,968) | 54 | 9416 | `cam.greet.04` | 9406:0xf0 |
| [944,968) | 140 | 10514 | `e.ipp.02n` | 10512:0xf0 |
| [968,1008) | 63 | 9423 | `cam.greet.lines.04` | 9413:0xf0 |
| [968,1008) | 141 | 10480 | `e.ipp.02` | 10478:0xf0 |
| [1000,1020) | 133 | 663 | `fadeout` | 610:0xe9 |
| [1020,1036) | 34 | 8431 | `cam.hund.01` | 8423:0xf0 |
| [1020,1036) | 146 | 10517 | `e.ipp.02nnn` | 10515:0xf0 |
| [1036,1056) | 29 | 8434 | `cam.hund.01n` | 8426:0xf0 |
| [1036,1056) | 147 | 10534 | `e.ipp.02nnnn` | 10532:0xf0 |
| [1056,1088) | 44 | 8896 | `cam.break.hund.00` | 8887:0xf0 |
| [1056,1088) | 148 | 10535 | `e.ipp.02nnnnn` | 10533:0xf0 |
| [1088,1136) | 68 | 9056 | `cam.breakout.01` | 9054:0xf0 |
| [1088,1136) | 116 | 10524 | `e.ipp.03` | 10523:0xf0 |
| [1136,1184) | 109 | 9991 | `cam.r2t.rosen.01` | 9990:0xf0 |
| [1136,1184) | 149 | 10542 | `e.ipp.02nnnnnn` | 10541:0xf0 |
| [1184,1216) | 111 | 3539 | `cam.bridge.under.01` | 3537:0xf0 |
| [1184,1216) | 151 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [1216,1232) | 56 | 3538 | `cam.tumble.bridge.01` | 3536:0xf0 |
| [1216,1312) | 125 | 10452 | `e.ipp.01` | 10448:0xf0 |
| [1232,1248) | 107 | 8897 | `cam.break.hund.01` | 8888:0xf0 |
| [1248,1312) | 101 | 9057 | `cam.sun.down.01` | 9055:0xf0 |
| [1312,1392) | 100 | 6023 | `wxdfssdfsasd` | 6008:0xc1 |
| [1312,1408) | 90 | 6071 | `cam.always.down.01` | 6070:0xf0 |
| [1312,1408) | 131 | 10447 | `e.ipp.01fin` | 10443:0xf0 |
| [1408,1424) | 139 | 663 | `fadeout` | 610:0xe9 |
