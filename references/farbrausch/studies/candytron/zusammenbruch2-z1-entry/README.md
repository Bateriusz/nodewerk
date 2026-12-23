# Original Global38 (`zusammenbruch2`) ensemble at beat 248

Open [z1-ensemble-entry.nwgraph](z1-ensemble-entry.nwgraph) as a detached, one-tick ordinary Render11 graph. The original source performer `z1` is ahead of the same room in this sample. The existing room-and-pillow study, applied post, point/directional lamps, source camera and movie master are not replaced. This is not a full callback, a rendered frame, original-fidelity proof, a release package or a physical-device result.

## Source and exact owner

[Original `z1` creation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2348-L2365) loads the original compact `babe.mesh` with frame range `[11,15]`. [Global38](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2411-L2457) reuses that specific scene before the pillow and room. The original master tick **5,410,787** is the first 48 kHz tick at source beat 248. At its phase zero, [Spline77/dispatch](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3876-L3881) adds `0x2a00` Q16, selecting key 11→12 at `672/1024`. This is not the previous shot's frozen frame or an animated stand-in.

The pinned PAC binds seed123 at decoded instruction 17019 and actual z1 `Babe` at 17266. Bday's preceding authored `SelectRandom` consumes `606+1172+586` draws from the original allocated topology (vertices, edges, faces; not live-only vertices). The subsequent **22** exact initialization calls before z1 are preserved by the derivation receipt (roster SHA256 `b1927eef8aedfb98a9f051cf85ef21c7ae62709972f97c918eb8004d7752e8ad`); those remaining extrusion/material assembly/post allocation operations do not consume the shared PRNG. The z1 original compact entry state is `7d5cf4d0`. Exact full source bytes are not copied into this patch.

The local original 884 control representatives and 970 source face rings are posed from that exact input and use the explicit source preplacement, one editable subdivision and inherited two source-authenticated affine locals + common origin. The existing Water graph at the author base is reused **only** for both already present image/pass recipes bound to the _same original named material_ `blue_room_babe_mat`. Bodies/UVs are not inherited from Water. No hidden old layers are exchanged. The room/pillow/post study's callback curves are not retimed beyond its entry point; observed position/Euler/clip/zoom/light inputs remain the same. Glyph adaptation and previous room/pillow limits still apply.

## Verification

Author base #413 H `f82eb79f67aa1decf37219d64b8b53f3f7bc5d46`. Ordinary stock `nodewerkc validate` accepts 38 nodes, native canonical `sha256:v1:b73d63e2867bd5289a818cbf3319762ad3e107487ff0c99655e770c3f6228982`. Raw graph SHA256 `e045e76bd5d4bf72177a4e32d4fcaf5545815e6f05aba8d2f6b9758508a76092`. Focused FHD source lower accepts 77 roles, 184,033 UTF-8 HLSL bytes; vertices/indices are `3710/22260` z1, `674/4032` pillow and `1190/6144` room. At true original viewport ray `(368.5,657.5)` on the logical 1024-grid, the actor front is `0.9712749821` before the room `9.9901431775`; the pillow misses. That ray is an independent geometry/camera/unchanged-owner control, not a full pixel observation.

From the repo with the exact admitted author base materials:

```sh
python -B derive_z1.py NODEWERK_ROOT ORIGINAL_CSL ORIGINAL_PAC ORIGINAL_BABE_MESH OUTPUT_DIR
python -B check_z1.py NODEWERK_ROOT z1-ensemble-entry.nwgraph
python -B NODEWERK_ROOT/tools/nodewerkc.py validate z1-ensemble-entry.nwgraph
```

No timeline integration, added master coverage, full z1 skeletal animation, DXIL, Windows, CI, UHD or visual/device claim. Source scene and Babe geometry/model animation are attributed to Farbrausch and gizmo, provided in the pinned Farbrausch [CC BY 3.0 source data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). The source math follows the existing GenThree BSD-derived compact reader.
