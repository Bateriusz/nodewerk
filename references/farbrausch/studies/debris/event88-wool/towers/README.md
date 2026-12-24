# Event88 original rotating-world tower wall cohorts

Continuation of the [independently reviewed Event88 road/bridge source
scene](../bridge/README.md). Original fr-041 Debris by
theunitedstatesofamerica/fiver2 and Farbrausch, [pinned visual author
projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
No original source bitmap, music, executable, video or rendered frames redistributed.

Both original visual projects agree on the distinct source branches
2381→2379(+9 source X)→2377→2348(yaw .09999998658895493,
offset 16,-40,-24)→2308→2285 and 2377→2374(offset -8,-56,0)
→2326→2309, each reaching source donor13635→13633→13629→13623
→13600→13588→13574. The actual original closed donor 13574 is
16×6.5×3.5, flag5 crease and bottom origin; source six vertical
Mesh_Multiply originals at 6.5 pitch, mesh scale1.25, then distinct
Scene_Multiply repeats 2308×3 /2326×2 with .9900000095367432
uniform step and +48.75 source Y. These are thirty genuine separate
opaque source panel placements, with actual donor material30319
retained as the existing matte receiver-only adaptation.
Original texture, authored shadow material and UV response not claimed.

The actual source parent 1861 yaw/offset, animated 1886 Z turn,
1898 Z translation and 1915 named cubic translation are inherited
from the actual already admitted road_0_0 owner. Child offsets use
that actual road tile's original pre-owner center (-512,0,-512)
rather than inventing dummy geometry. The four moving source road
patches and thirteen separate static bridge owners remain verbatim
at their authored JSON records; source lights, camera and prior
materials unchanged. Existing finite-patch marker preserved.
Stock CLI passes 18 nodes; current scene 47 genuine retained owners.
Independent original source corners at five selected times match
actual stock matrices within .000215 world units. Nine actual nearer
FHD tower occluder rays at all five selected-time witnesses across
both source cohorts; nine previous bridge/road witness pixels
remain identical owner/depth/RGB, two legitimately gain a nearer
new source tower rather than falsely retaining the old visible owner.
Ninety actual tower primary-ray hits with paired point-occlusion misses verify receiver-only policy. Actual stock Studio transform edit, Undo, save and reopen passed.
Actual stock three-profile selected source link passes three roles,
7808 B scratch, 13 frame operations each.

Source time [620,640), canonical [9107505,9401296), selected local
[0,293791) unchanged; same cropped carrier and master placement.
The changed leaf adds no new original-axis beat coverage. Authentic
other bent bridge and deeper housing, rails/glass, other source
visual layers, original textures/shaders remain omitted.
No complete original visual fidelity, displayed playback, native
DXIL/RTX, whole-current source lowering or FINAL claim.

Reproduce with authorized visual source held locally:
```sh
study=references/farbrausch/studies/debris/event88-wool/towers
git show 89182fde7fad2fddc61f44ddb2a5ea7593d20587:samples/debris-village-study/wool-88.nwgraph >/tmp/wool88-prior.nwgraph
python -B "$study/towers.py" --repo "$PWD" --inputs /path/to/visual-projects --base /tmp/wool88-prior.nwgraph --out /tmp/scene-88-towers.nwgraph
cmp "$study/wool-88-towers.nwgraph" /tmp/scene-88-towers.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-88-towers.nwgraph" --prior /tmp/wool88-prior.nwgraph
python -B tools/nodewerkc.py validate "$study/wool-88-towers.nwgraph"
```
