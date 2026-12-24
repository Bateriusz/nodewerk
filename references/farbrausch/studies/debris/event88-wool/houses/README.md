# Event88 original low-house components in the rotating world

Silent editable geometry based on the [pinned visual author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris)
for original fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
project, image, audio, program or video redistributed.

Continue the [source road, bridge and tower leaf](../towers/README.md).
Both pinned visual source projects independently authenticate the distinct
source moving scene through 2377→2372→2358→2405→2404.
The actual donor o.house.c2d01.low 10410 has four closed cuboid components
(10311, 10313 and two 10289 under original half-turn repeat 10312).
Each source flag15 retains bottom-origin and closed topology. Mesh TransformEx
10387/10376/10367 is UV channel 5→5, and UVProject10356 maps UVs,
not source positions; see [original operator table](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkops.cpp)
and [Mesh source](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp).
The source mesh is uniformly scaled 1.25 under 2390/2391.

Actual branch 2401 emits identity-first 2397 outer repeat (selected
first), then 2395 six originals translated (+48,0,+16) and 2393 two
originals with scale .949999988079071 and +56.25 Y after source
.14800000190734863 yaw 2392. The second outer 2397 anisotropic
iteration is not included: X/Y scaling after inner oblique yaw may shear
the cuboids; do not replace with approximate boxes. Separate actual
2402 original occurrence scales X .875 before .375 turn and translates
(-37.625,96,11). The original parent2372 and shared2379 offsets, and the
previous actual road-world transform chain apply to all 52 new components.
The original render-to-texture material 10399 is a declared stock matte
geometry adaptation only; neither its texture content, UV response nor
source shading is represented. New receivers are explicitly excluded from
the existing point-shadow caster roster, preserving previously admitted
source adaptation; no original shadow-parity claim.

Current actual leaf 99 owners; 47 previous object records and prior
camera, lights, finite patch and material controls unchanged. Independent
2080 source corner comparisons across five phase samples match actual
stock matrices within .000219676 world units. Ten genuine new nearer
FHD CPU witnesses, including both actual branches and all five selected
times; nineteen previously documented owner/depth/RGB witnesses exactly
unchanged and one now legitimately occluded by an actual nearer source
house. Seventy-eight direct exposed-face primary hits with paired
point-occlusion misses verify receiver-only behavior. Overlapping actual
house components are not falsely counted as separate exposed-face hits.
Stock Studio transform edit, Undo, save and reopen passed; actual
FHD/QHD/UHD focused scene lowering emits three roles, 16336 B scratch
and 13 frame operations. The exact visual leaf SHA-256 is
fdbe55615e62a483a6ee6c48865b90c2eda76c9662a624eac6c2ba8ac3505241.

No new master beat coverage or clock change: [620,640), canonical
[9107505,9401296), selected local [0,293791), as the existing leaf.
Remaining unlike material/texture, original shadow response, remaining
anisotropic repeat, bridge rails/glass and other effects are not proven.
No actual native/displayed playback, DXIL/RTX, whole-current source link,
full picture fidelity, soundtrack or FINAL claim.

Reproduce with authorized source projects held locally:
```sh
study=references/farbrausch/studies/debris/event88-wool/houses
git show 3ff7db2e5809f4aba3ddcddcc63d6aeccf277456:samples/debris-village-study/wool-88.nwgraph >/tmp/wool88-prior.nwgraph
python -B "$study/houses.py" --repo "$PWD" --inputs /path/to/visual-projects --base /tmp/wool88-prior.nwgraph --out /tmp/scene-88-houses.nwgraph
cmp "$study/wool-88-houses.nwgraph" /tmp/scene-88-houses.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-88-houses.nwgraph" --prior /tmp/wool88-prior.nwgraph
python -B tools/nodewerkc.py validate "$study/wool-88-houses.nwgraph"
```
