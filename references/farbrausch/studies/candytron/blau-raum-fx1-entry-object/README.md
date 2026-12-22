# Candytron Global42: the extruded solid at the entry pose

Open `object.nwgraph` in Studio. The third object in [the final 1.01 Global42 scene](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2695-L2740) is neither the performer nor the room. This editable study restores its solid, original two-pass material, placement under Label 39, and two original point lights. It reuses the real [entry camera and terminal ADD/MUL](../blau-raum-fx1-entry-room/) on the unchanged [264.8125,280) beat window, ticks [5,777,597,6,108,953). Geometry and light placement show **only the original entry pose**. The actor, room, font imagery, animated common parent and intermediate spatial post are not supplied. No replacement object, soundtrack or shipping cut is added.

## What changes in the picture

Nine selected quads of the 9×6×14 closed box form twisted projections. In the 1024-square logical viewport, the interior ray at (161.5, 778.5) meets the exposed solid at view depths 0.631881 and 0.707280 (opposite windings). With either the original unextruded cube or the common parent omitted it misses both. This is a geometric control on the isolated solid, not a claim about final visibility against the absent room/actor or original pixels.

The original 528 quads have 530 positions and 1,056 edges. In [release source selection](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L4995-L5015), seed 123 skips 1,586 draws and threshold 5 selects faces 11, 62, 70, 115, 297, 319, 353, 512 and 514. This is not the neighboring pillow's seed-123 topology. Each of four steps has its own selected-cap vertices and side quads. [Per-corner normals and EWK](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L1061-L1144) displace vertices by one quarter of 0x13300/65536, scale about each displaced center, then rotate around the origin. Do not rotate about the cap center or extrude the entire box. UV0 starts as the original position's XY on the uncreased cube; newly copied vertices inherit UV0, which the subsequent positional displacement does not rewrite. The resulting 674 positions, 672 oriented quads and 2,688 halfedge ranks go through one ordinary cage subdivision: 2,690 vertices, 16,128 indices. The construction uses ideal square coordinates and floating arithmetic, not x87 bit compatibility.

The two passes use the [same `blue_room_babe_mat_static` owner](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2651-L2697) as the shipping start003 material, not the differing regular `blue_room_babe_mat`. The first replaces with the camera-reflection glow map and final pass-zero specular power 5.515625; the next uses the authored UV translation, procedural gradient and five glows with smooth blend. Both passes normalize normals and test and write depth. The material textures remain procedural, not imported images. Stock editable subdivision and RGB/lighting arithmetic do not demonstrate old D3D9 precision.

## Reproduce

From the repository root, set `S=references/farbrausch/studies/candytron/blau-raum-fx1-entry-object`. With the pinned original final CSL (SHA-256 `11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb`):

```sh
python "$S/derive.py" /path/to/candytron_final_064.csl
python "$S/check_object.py" /path/to/candytron_final_064.csl
python tools/nodewerkc.py validate "$S/object.nwgraph"
python tools/nodewerkc.py compile-package "$S/object.nwgraph" /tmp/object.nwp --dxc /path/to/dxc --allow-unpinned-dxc
python tools/nodewerkc.py inspect --allow-dev /tmp/object.nwp
```

The check uses NumPy and tests wrong seed/skip, material order, source window, pose and missing extrusions. The ordinary validator accepted 16 nodes. Studio's headless application edited specular power, undid the edit, saved a layout change and reopened it with identical semantic digest. The local FHD developer DXC 1.8 dev 4662-416fab6b built a 251,693-byte package (28 shader roles); stock inspection accepted it. This is not GPU playback, a Windows/RTX result, UHD, a qualified release, CI, or a master link. No new native dependencies or CI jobs.

Original authoring data: Farbrausch Candytron, [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE); geometry, terminology and material/scene settings adapted to editable Nodewerk operators. Source files are not included.
