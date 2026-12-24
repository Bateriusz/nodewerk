# Event31 original closed metal joint source components

Continue the [original Event31 OPNV deck occurrence study](../README.md)
without replacing its existing source camera, road or three deck strips.
Original fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch,
[pinned visual author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
project, image, audio, program or video redistributed.

Both pinned visual projects authenticate actual Event31, alongside
independent Stripes117 and Post127, over original [208,224) beats,
canonical [3055421,3290454) / 235033 local ticks. The selected original
OPNV scene 13524→13520→13517→13511→32356→32341→32311→32679→32674
→32672→32667→32663→32655→32646→32634→32620→32604→32585→32571
contains five distinct static support branches 32552–32556, each
reaching original base closed cube32139 (flag7, .5×1×.25 source units,
bottom Y). Original quarter turn permutations are X then Y where
applicable; source 32556 alone uses both X and Y quarter turns.
Retain the actual distinct positive scales and offsets. The original
32585 half-turn repeat emits two copies, followed by -9.375 X,
-6 Z then 32646 two Z copies at +12. Existing 13517 uniform1.25
origin scale and 13520 +54,-.125,-100 source translation apply.
Each source shape is axial after exact quarter-turns, so stock
axis-aligned closed box support retains the exact original geometry
without a fitted proxy or new operator. Actual original source UV
TransformEx32533–32537 and 32162/32173/32184/32193 are channel5→5,
not source position transforms; see [original operator table](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkops.cpp)
and [Mesh implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp).
The source duplicate 32264–32256–32248 .99 inverted/material pass
is not substituted as a second opaque volume, and is omitted.

Twenty genuine base closed support components, 27 current leaf objects.
Original material32513 is a declared stock metal adaptation; original
texture, UV, inverted shell response and historical shading are omitted.
Base closed path has no ShadowEnable suppression; preserve existing
point7664 casting and four road exclusions verbatim. Actual stock
positive primary and point-occlusion controls for all20 new exposed
components, while old leaf misses at each of those controls.
Independent 160 original source corners match actual stock boxes
with zero measured coordinate difference. Ten genuine new FHD viewport
hits at five source phases where prior leaf saw no geometry.
All12 previously documented deck/road/letterbox witnesses retain
identical owner/depth/RGB. Actual stock CLI validates 16 nodes with
no diagnostics, actual Studio geometry transform edit, Undo, save and
reopen, FHD/QHD/UHD focused actual source roles 3/4496 B/13 ops.
Graph SHA-256 7fbeecf12174f21d741495b4b65471224aee2f575561ac6bcac429715b6e5d14.

This is a detached progressive source leaf, not actual master admission
or new linked beat credit. The public master remains 32 cuts, 760 of
1425 beats; existing Event72 stock source time unchanged. Actual other
bridge supports/rails/bends, the central particle actor, Stripes117,
Post127, city, sky and original material response remain unrepresented.
No full visual parity, whole-current source link, native/DXIL/RTX,
audio, extra CI or FINAL claim.

Reproduce with authorized visual source held locally:
```sh
study=references/farbrausch/studies/debris/bridge-opnv/joints
python -B "$study/joints.py" --repo "$PWD" --inputs /path/to/visual-projects --base "$study/../bridge-opnv.nwgraph" --out /tmp/bridge-joints.nwgraph
cmp "$study/bridge-opnv-joints.nwgraph" /tmp/bridge-joints.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/bridge-opnv-joints.nwgraph" --prior "$study/../bridge-opnv.nwgraph"
python -B tools/nodewerkc.py validate "$study/bridge-opnv-joints.nwgraph"
```
