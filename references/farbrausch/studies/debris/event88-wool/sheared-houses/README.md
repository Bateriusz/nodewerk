# Event88 original second low-house affine cohort

Silent editable visual geometry from the [pinned author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris)
for original fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch,
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
project, image, audio, program or video redistributed.

Continue the [first authentic low-house source geometry](../houses/README.md):
the same source 10410 four closed cuboids, original 2392 oblique
(.14800000190734863 turns) yaw, 2393 two vertical repeats, and 2395 six
horizontal repeats. The prior increment intentionally omitted the second
2397 original outer iteration because its scale (1.125,1.125,1) is applied
AFTER inner oblique yaw and before its original (8,0,80) translation.
The actual transformed X/Z axes have normalized dot product .1124412111,
not zero; an oriented box cannot faithfully preserve this affine shape.

The established stock nested geometry graph now provides the exact source
order: existing box prototype → stock Y rotate → stock positive
anisotropic scale, with no new engine op, no fitted boxes and no
new analytic-surface policy. It places 48 original second-cohort
closed components. Both source projects authenticate the same 2397
raw rows; the original second transform must be applied BEFORE outer
2401 (-96,0,-32), 2372 and 2379 parent offsets. The actual previously
admitted moving road_0_0 parent remains the source world owner. Existing
first cohort graph, prior99 objects/material/camera/lights/finite patch
controls remain verbatim. The material10399 matte receiver adaptation
is unchanged; original R2T imagery, texture, UV and shadow response are
not represented.

Independent actual source points are evaluated against the current
stock nested geometry field in its actual current world pose at
five source phases. 1920 source corner field residuals max .000192467,
480 interior/exterior points have correct signs and minimum field
margin .0462288, and explicit source nonorthogonal axis proof above.
Ten current narrowed FHD viewport rays hit actual nearer source surfaces
across all five selected times, all thirty earlier documented witnesses
retain exact owner/depth/RGB. Seventy-two actual exposed-face primary
hit / point-occlusion miss pairs support the receiver-only adaptation
without counting overlapping internal faces as exposures. Stock CLI
validates 54 nodes and no errors. Stock Studio edit, Undo, save and
reopen and FHD/QHD/UHD focused actual source links pass three roles,
24208 B scratch and 13 frame operations. Graph SHA256
94f8fd0584327cf5623a6ca43d5ef02bd9e7386f075441fa481d2c02dcc7a1ab.

Same-cut master [620,640), canonical [9107505,9401296), selected local
[0,293791) unchanged. No timeline credit, original visual material
fidelity, whole-current source link, native/DXIL/RTX, audio, or FINAL
claim. Rails/glass, other geometry, original R2T texture/material and
source effects remain open.

Reproduce with authorized source projects held locally:
```sh
study=references/farbrausch/studies/debris/event88-wool/sheared-houses
git show 246e2e97a1053895e37ebc231f969585d274b57c:samples/debris-village-study/wool-88.nwgraph >/tmp/wool88-prior.nwgraph
python -B "$study/sheared.py" --repo "$PWD" --inputs /path/to/visual-projects --base /tmp/wool88-prior.nwgraph --out /tmp/scene-88-sheared.nwgraph
cmp "$study/wool-88-sheared.nwgraph" /tmp/scene-88-sheared.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-88-sheared.nwgraph" --prior /tmp/wool88-prior.nwgraph
python -B tools/nodewerkc.py validate "$study/wool-88-sheared.nwgraph"
```
