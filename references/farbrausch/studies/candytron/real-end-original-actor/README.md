# Candytron finale: original actor occurrence

Open `scene.nwgraph` in the ordinary graph reader. This silent, detached study replaces only the interim [performer cage recipe](../real-end-performer/README.md), not the sample master. It retains the original scene-derived viewport, filtered beam, light, two performer material passes, Label 10/Spline 88 rigid animation, and cut `[8,945,252,9,673,418)` (source beats `[410,443.375)`). Credits, historical x87 and GPU raster equivalence, visual acceptance, and the final assembly splice are out of scope. No source binary is redistributed.

## What is new

- Read the pinned 12,738-byte `babe.mesh` asset through its `ryg` footer. The compact stream supplies 954 vertex rows, 884 representatives, 970 live/12 hidden faces, 1,855 edges, 40 keys, 165 tracks and 89 bones. The original ordered faces, halfedges and twins also agree with the previously accepted independent topology.
- Replay the actual [packed finale occurrence][pac]: `SelectRandom` at byte 10,311 resets to 66 on Cube(2,2,2); its 26 vertex, 48 edge and 24 face decisions consume 98 draws. The exact ordered 108-call roster up to the actor contains 102 built-ins and six script calls, counts the text/GDI and FX chain setup calls, and contains no intervening position PRNG consumer. The checker binds the offsets and verifies the SHA-256 of their ordered little-endian `(u32 offset, u8 opcode, u32 index)` tuples.
- The [source scene][csl] and PAC agree: at byte 11,608 the finale `Babe` supplies `[3,3]`, phase `0x0249`, and recording flag 0. Start state is `0x6de2bacc`; the [position decoder][decode] consumes 1,593 draws and ends at `0x0fbbaa16`. Recover the positions and UVs from this occurrence. The source key-3 skinning, Y translation and uniform scale are replayed in binary64, then handed to the existing stock subdivision. These are authoring values, not a claim about final x87 ULPs.
- Different entry state matters. Against the previously retained independent `start003` donor, the separate old-seed reproduction agrees to at most 5.424e−7 in UV and 8.065e−5 in a placed position component. The correct and old-seed reproductions differ by 0.006665 in the cage. A normalized graph diff permits no change outside the actor recipe. At phase 32768, the beam is unchanged and on an interior actor-only sample at (251.5, 255.5) on the CPU's 1024-square coordinate chart, nearest depths are 1.700211675 versus 1.699794014 for the historical donor. This is a geometric control, not a rendered pixel comparison.

## Repeat the bounded checks

With the four original files from the same pinned upstream revision and NumPy installed, run from this directory:

```sh
python derive_original.py PATH/candytron_final_064.csl PATH/genmesh.cpp \
  PATH/candytron_final_064.pac PATH/babe.mesh --check-geometry
python ../real-end-performer/check_scene.py scene.nwgraph
```

The stock FHD Render11 lower emits 46 shader roles (103,656 UTF-8 bytes), actor 14,840 vertices / 89,040 indices, beam 1,014 / 5,184, and PSO order `12 / 14 / 12`. The two cull readings have distinct self-occlusion depths. No DXIL, playback, device, CI or shipping master check was performed.

Original procedural data: Farbrausch Candytron, [CC BY 3.0][assets]. The compact decoder adaptation retains the original code notice.

[assets]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE
[pac]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.pac
[csl]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1523-L1610
[decode]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L4063-L4180
