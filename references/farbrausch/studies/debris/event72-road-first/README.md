# Debris Event72 first-exposure road — detached, one local tick

A separate editable one-frame/one-tick study, not a crop camera/motion
implementation and not a second master. Original fr-041 Debris by
theunitedstatesofamerica (fiver2 / Farbrausch);
[author sources](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
project, textures, executable, music or movie is redistributed.

Pinned comparison: #412 d9b4daa81fe5713ffefe4759a5c9cb787973fc42.
The already-published Event72 first exposure stays intact; this derived
graph preserves its exact camera/aperture, cube, three lights and one
tick. Only the road layer was added. Both exact v14 author projects
confirm the selected active path:

```
Event72: 7713→7704→7694→7654→7747→7743→7737→7732→7723
→7797→7790→7785→7771→13497→13496→13495→13492→13479
→13472→13471→13468→13465
```

Source material binds 13468→24162 (`m.concrete.darkspots03`);
the same original source geometry is independently represented in
the published Event52 component. This lane removes that *other
occurrence's* chart and Y placement, not the underlying raw geometry
or authored UV layout. Original grid 13465 is 16×16, X×2 and Z×2
repetition by 256, XYZ centering raw mask7 and normal recompute.
Represent each coplanar grid as one exact finite top plane covering
256×256 author units with the matched mirrored-X UV endpoints
(99,0)→(3,96). No thickness/cube fallback on the visible surface.
The distinct Event72 Scene_Transform7785 supplies −260 source X,
and the actual joint ancestor7743 supplies +64q source Z before
projection; 7737 is identity, not another second transform. The
canonical .k's Buzz sample local 0, absolute 2350324, is
q bits 0x3d99999a; the secondary .k corroborates structure, not
timing. Retain all original first-view geometric owners; source
material/texture fidelity remains held. The gray base is a declared
Common adaptation using this shot's source ambient. The three
raw source light flags are zero; the stock finite receiver requires
a version2 point-shadow policy, so the initialized caster apparatus
has **empty light selection** and the road objects are explicitly
excluded. No new shadows are introduced.

The `receipt.json` records four real road top hits and exact UV
(39,36) at their control samples, and refusal from underneath,
outside or in a shadow-caster query. At a fixed world sample just
next to the Z seam, the authentic inherited +64q yields the far
repeat and V≈95.10, whereas resetting q to zero incorrectly selects
the near repeat and V≈0.90. Independent perspective/plane depth
matches the actual renderer at nine FHD pixel centers; the unchanged
old cube-only study sees sky there. Letterbox sample remains black.
Real public `nodewerkc validate` source-admitted one standalone
primary without diagnostics. Ordinary FHD linked scene lowering
also emitted actual CSMain/FilmPrepare/FilmRefit and 960 B prepared
scratch. The published one-tick control is not replaced; no
device/image parity, DXIL, package ship, CI, or master proof.

Locally:
```
python -B road_first.py --repo /path/to/clean/nodewerk \
  --inputs /directory/with/both/official/k --out /tmp/confirm-e72-road
python -B /path/to/nodewerk/tools/nodewerkc.py validate \
  /tmp/confirm-e72-road/event72-road-first.nwgraph
```

Stock finite receivers permit only **static** transforms. This
one-tick proof cannot be advanced by pasting a road track into that
static operator or weakening CZ4's peer opt-in exclusions. A full
initial Event72 shot needs the exact shared Buzz phase for moving
road/cube/two lamps, genuine source lighting/material/post, and
separate reviewed receiver/applicability and montage decisions.
No shared files or source graph were changed by this study.
