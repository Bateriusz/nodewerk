# The first collapse: original room, lights and diamond filter

This editable study isolates the room in Candytron final 1.01's first `zusammenbruch` callback (packed global 36, store at byte 17683). Its **authored** half-open interval is [245.375, 248) beats, or [5,353,516, 5,410,787) master ticks at 48 kHz. This is the shot immediately before [the second collapse](../zusammenbruch2/README.md), not a variant of the second shot's camera or a patch to the production master.

The original callback renders the `z1` performer first and the room second. This study retains only the room, using the established editable 66-point/64-face room cage (1,190 vertices and 6,144 indices after stock refinement) and its two inherited material passes, in order. The existing `030` contours remain an approximation rather than original font data. The room's label-3 transform follows original Spline 48 on the 44.1 kHz source ratio; the distinct fixed camera comes from the same first-cut viewport. World geometry, the eye and the point lamps are translated consistently by the same scene-origin change. Both inherited projection space terms are camera-relative; the direction sources are not translated. Original viewport planes 0.125/256 become 0.03125/64 under the stock hierarchy's quarter-scale view conversion. These coordinate properties do not claim identical original floating-point output.

All four original light records are represented in source order: point, directional, directional, point. The check extracts original placement/direction, gain and BGR light channels, with the common transform applied once. These are source parameter bindings, not a match of original driver lighting. Spline 48 animates the room, not these four sibling lights. Spline 47 and the performer are not implemented here.

The first original axial diamond samples the 1024×1024 scene directly into the 128×64 pool. Its radius is 9/16 of an **input** texel. The next two stored radii are 9/8 and 9/4 in **pool** texels, with pair weights 64, 64, 93 across all three passes. Tint subtracts RGB (255, 163, 80) at gain 256, then the original additive presentation mode runs on this **room-only** input. The first shot does not use either of the subsequent shots' tint values or a late multiply layer. No seed resample is inserted before the first diamond. These stock operations reproduce the authored sequence for the provided subset, not the original composed image.

## Reproduce

From the checkout, with the local final 1.01 CSL and compiled PAC:

```sh
python references/farbrausch/studies/candytron/zusammenbruch1/check_collapsed_room.py /path/to/candytron_final_064.csl /path/to/candytron_final_064.pac
python tools/nodewerkc.py validate references/farbrausch/studies/candytron/zusammenbruch1/collapsed-room.nwgraph
```

The optional checker verifies both source identities, packed builtins and blur arguments, the exact window, the camera and room operators, four typed light records, retained material order and filter steps. Ten separate control mutations were rejected, including a moved anchor, unscaled clip distances, a donor range's room curve, incorrect light ownership, tap order, gain, tint and an invented late multiply.

Ordinary local stock developer compilation and package inspection succeeded for FHD (170,358 bytes, SHA-256 `4a31c7dd01b9e4943e9688519136563e4c5369f71b15ba5615d2afb4778ae1ba`) and QHD (170,354 bytes, `ab7e24c61930d805c0fe2198ebbda301ed70852f70689517cb6354965b96c503`); QHD changes only output extent. Both compile 29 specialized shader roles and use the same 57,271-tick audio-independent study clock. The unchanged standalone UHD route fails closed on the 132,710,400-byte output buffer, above the 67,108,864-byte Common limit; no bounded whole-film route or timeline splice was attempted. No Windows/native playback, original device comparison, soundtrack, or production artifacts are included. This is not a complete shot.

Original Candytron by Farbrausch. The source-derived graph adapts the [final 1.01 scene](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2378-L2409) and the [original callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4294-L4301) under [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). Generation changes include the existing Nodewerk cage/texture encoding, world-origin conversion, and the intentional omissions above. No original font, music or raw project payload is included.
