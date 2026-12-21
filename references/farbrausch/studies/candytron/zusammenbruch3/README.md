# Candytron final 1.01: Zusammenbruch 3 room study

Open [collapsed-room.nwgraph](collapsed-room.nwgraph) as an independent editable graph. This is the room branch of packed global 39, not the complete third collapse or a shipping-master change. Its original callback is [254, 264.8125) beats, or [5,541,693, 5,777,597) master ticks at 48 kHz. The local edit window keeps that master clock origin. The entry, midpoint and last included tick use phases 0, 32767 and 65535; neither outside boundary is part of the cut.

The fixed PC16735 viewport uses the same translated origin as the room and point lights, with its own position, Euler angles, zoom and clip interval. Label 3 receives the original X-only Spline 97, not the neighboring camera and room curves. Four lights retain point/directional/directional/point order, independent colors and gains. The stock editable proxy cage and two room material passes are reused; the textures and inherited `030` contours remain approximations. The branch does not include the performer, original blur, tint or late Layer2D blend. The required stock secondary RGB transport is neutral, not a reconstruction of those effects.

## Reproduce

From the checkout, using the original final 1.01 authoring files:

```sh
python references/farbrausch/studies/candytron/zusammenbruch3/check_room.py /path/to/candytron_final_064.csl /path/to/candytron_final_064.pac
python tools/nodewerkc.py validate references/farbrausch/studies/candytron/zusammenbruch3/collapsed-room.nwgraph
```

The checker pins both original file identities, derives callback, transforms, lights and camera data from the CSL, and compares the editable graph. It checks the original half-open clock and rejects five controls: the preceding callback start, its rolled camera, a wrong room rotation axis, invented tint, and a duplicate light owner. PAC input is authenticated by SHA-256; this checker does not independently decode PAC instructions. The stock cage has 1,190 refined vertices and 6,144 indices.

Local stock validation and Studio edit/Undo/save/reopen passed. The stock planner admitted 28 roles, 8 roots, 13 resources, 17 bindings and two draws for one placement at all three extents. Standalone developer compilation/inspection passed FHD and QHD using Linux DXC 1.8 dev; the developer compiler override is not release qualification. Stock standalone UHD rejects the 132,710,400-byte output buffer at the 67,108,864-byte Common limit; the bounded whole-film route was not attempted. No device, original pixel comparison, master splice, artifact or new playable interval is claimed.

Original Candytron by Farbrausch. The source-derived graph adapts the [final 1.01 authoring data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl) under [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). Generation changes include the existing Nodewerk cage/texture encoding, world-origin conversion, and the intentional omissions above. No raw authoring payload is included.
