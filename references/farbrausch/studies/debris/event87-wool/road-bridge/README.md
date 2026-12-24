# Event87 actual moving road and independent tilted bridge

Continuation of the [previously reviewed Event87 wool camera and house/post
study](../README.md), same original credits and source licence. Original
fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch, [pinned
visual author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
assets, audio, video, executable or rendered frames redistributed.

Both original visual projects agree on the actual moving road route
1877→2239→2238→2231→2226(scale4)→2208→13497, beneath the existing
Event87 shared scene parent 1909→1895. Four genuine original upward
one-sided Grid13465 repeat/center surfaces have local side32 in the same
source chart. The existing actual fixed yaw −0.0700000077486 turns and Y
offset −56, followed by parent source Y yaw0.199999988*q and Y offset120*q,
are retained via the actual previously authored post anchor and exact
child offsets. Existing stock finite-patches renders one-sided planar
support using the actual current-frame affine inverse; no visible
thin solid, no static-receiver relaxation. Source street noncaster
13496 remains explicit. Original tessellation, UV texture and material
response not claimed.

The separate static branch 1910→1896→1883→33101 is the same source
lowshadow opaque bridge donor already independently source-recovered
for Event88, but this occurrence uses actual three (not two) −32 source Z
repeats and 1910 scale1.125, 0.125-turn Z tilt, offset
(84,140.375,−46.5). Thirty-nine genuine original source components:
three complete sets of the selected 32823 deck, left/right repeat
32804/32805 strips and four-by-two bracket32923. Source Cube flags5
mean crease/bottom-Y and do not delete the original closed faces.
All selected TransformEx rows are UV0→UV0, no spatial transform;
actual material32514 and source lowshadow noncaster retained with
matte Common adaptation. No opaque proxy for rail/glass or other bent meshes.

The previous 24 source house/post object records, both source lights and
original six-key camera remain exact; new leaf has 67 actual owners.
Only source geometry library, new material/caster rows, finite patches
and conservative bounds expanded. Stock CLI passes 30 nodes. Independent
original source 312 bridge corners match actual stock matrices within
9.931e-16 world units; rotating source road corners at five selected
times within .000173 world units, phase3.2783e-6 all selected ticks.
Twenty direct actual front hits, twenty back misses, twenty point-caster
exclusions and twenty old misses at road centers. Eleven actual new
FHD nearer viewport source hits: bridge at first four sampled times
and road at all five; all four previously reviewed source CPU
witnesses remain identical owner/depth/RGB. Actual Studio transform
edit, Undo, save and reopen passed; actual three-profile scoped
source link passes three roles, 11088 B scratch, 13 frame operations,
existing finite-patch marker. The previous graph and exact receipt
remain unchanged historical evidence.

The selected source clock remains [600,620), original absolute
[8813715,9107505), 293790 local ticks starting 32643 of 326433 carrier.
The changed leaf is used by the same existing master cut; no new
source-axis credits or whole-film source link. Original alternate scene,
particle path, rail/glass, other bent bridge geometry, UV/material
response and deeper scene remain omitted. No displayed parity,
native/DXIL/RTX or FINAL.

Reproduce with authorized visual source held locally:
```sh
study=references/farbrausch/studies/debris/event87-wool/road-bridge
git show f823da58063c0c577249062c87f53a2c1afb3d19:samples/debris-village-study/wool-87.nwgraph >/tmp/wool87-prior.nwgraph
python -B "$study/scene.py" --repo "$PWD" --inputs /path/to/visual-projects --base /tmp/wool87-prior.nwgraph --out /tmp/scene-87-road-bridge.nwgraph
cmp "$study/wool-road-bridge.nwgraph" /tmp/scene-87-road-bridge.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-road-bridge.nwgraph" --prior /tmp/wool87-prior.nwgraph
python -B tools/nodewerkc.py validate "$study/wool-road-bridge.nwgraph"
```
