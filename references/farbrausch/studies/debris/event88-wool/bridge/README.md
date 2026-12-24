# Event88 original lowshadow bridge: closed opaque subset

Continuation of the [independently reviewed Event88 moving road](../README.md);
same original credits/pinned visual authority/license. No original media
redistributed. The previous graph and exact receipt remain unchanged.

Both original visual projects agree on the separate actual source branch
1916 → 1900 → 1885 → 1874 → 33101 → 33100 → 33099 → 33098
→ 33095 → 32931 → 32920. Selected geometry is direct source
primitive 32823 plus left/right mirror-repeat primitives 32804/32805
and actual bracket 32923 with two half-turn occurrences and four
longitudinal +8 repeats (offset −12). All thirteen selected boxes
own original opaque material 32514 (matte stock adaptation only).
Original source translations, half-turns, repeated positions,
32957 anisotropic Y gain, 33100 Z offset, 1885 .625 mesh scale
and 1900 1.125 scene scale/Z turn survive.

Original source Mesh_Cube flags5 do not mean open faces. The [pinned
operator implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3112-L3242)
generates the complete closed mesh; bit4 places its origin at bottom Y,
bit1 controls crease, bit2 wraparound UV, bit8 UV scale. The selected
source paths contain no destructive face operations, and all their
TransformEx rows are UV0→UV0 (5,5), not spatial transforms.
Source Mesh_Multiply loops over count with the actual step transform,
as [defined here](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4156).
Source 33098 ShadowEnable false remains explicit stock caster-exclusion.
Rail/glass, other bent bridge meshes and deeper animated house geometry
are still omitted, not painted opaque substitutes.

The graph contains seventeen actual scene owners: all four moving
one-sided road patches and thirteen static closed bridge components.
Prior road/light/camera/material data and finite-patches declaration
are byte-equivalent at their authored JSON records; only new source
owners/material and caster-exclusions are appended. Original camera and
phase crop unchanged. Stock compiler validates 12 nodes; all 104 original
box corners compared to actual stock world matrices within 1.145e-16
world units. Eight actual FHD frame rays hit newly reconstructed bridge
halves/deck at first/middle/last; without bridge the nearer genuine
occluder is absent. Three actual moving-road witnesses are unchanged
in owner, depth and RGB. Actual stock Studio transform edit, Undo,
save/reopen passed; actual scoped FHD/QHD/UHD source link passes three
roles, 2896 B scratch, 13 frame operations each, finite-patch marker
preserved. The source increment was originally detached from the
30-cut master; the identical graph is now selected in a distinct
31-cut bounded composition admission at [3819276,4113067). Neither
receipt establishes native DXIL, RTX, full fidelity, visible playback
or FINAL.

Reproduce with authorized visual source held locally:
```sh
study=references/farbrausch/studies/debris/event88-wool/bridge
python -B "$study/bridge.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-88-bridge.nwgraph
cmp "$study/wool-88-bridge.nwgraph" /tmp/scene-88-bridge.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-88-bridge.nwgraph"
python -B tools/nodewerkc.py validate "$study/wool-88-bridge.nwgraph"
```
