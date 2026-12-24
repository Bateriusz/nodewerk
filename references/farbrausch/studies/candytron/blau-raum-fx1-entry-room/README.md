# Candytron Global42: the Global42 room at the first exposed pose

This standalone editable Render11 scene adapts Farbrausch Candytron
1.01's original [Global42 scene][scene], with neither audio nor a master
edit. The original source interval remains **[264.8125,280)** beats /
**[5777597,6108953)** at 48 kHz, with the original 20,045-source-samples
per beat and 147/160 clock. The room and its two genuine affiliated
lights hold only at the **first exposed pose** (source phase zero).
The two independently proved terminal draws follow their original
curves for the full source window, acting on this entry-room study.
This does not validate the full animated shot or final room pixels.

The actual viewport has fixed original eye
(−0.841156, −0.601593, +2.214844) and Euler angles
(−0.050278, +2.710938, 0) in source units, not the following shot's
moving viewport. The room inherits Label 3, the Global42 room-scale
parent and then Label **39** in that order. The latter uses Spline107
yaw **+0.40625** plus the original base and the Spline108 entry
translation. The terminal neighbor in Spline108 is at **68608/65536**;
the exact stock curve rejects it. The graph deliberately does not
discard that neighbor, stretch the path, or fake its dynamics.

Both original point lights are present and use Label39 once before the
stock reflected quarter chart. Intro light channels/amplitudes respect
the original BGR-derived `GenLight::Set` binding and that path's
(1,0,0) attenuation. The room cage and mapped textures are the existing
editable room adaptation, not the original meshes/font texels. This
candidate attaches the existing reviewed [ADD then MUL recipe][layers]
to an actual stock viewport on the right source clock. CPU RGB
controls distinguish the correct order from reversed and missing draws;
the result is verified in the normally emitted output shader.

The performer and animated extrusion are absent. The intermediate
source FXColor, Blur8, ChaosBlur and FXMerge are also absent, not
approximated by the next shot's post. The retained mandatory Render11
intermediate contributes zero (tint gain 0); the real late layers
consume the intentionally incomplete direct room signal. No original
image, external renderer, original executable, physical frames, or
GPU equivalence are claimed.

Run `python check.py /path/to/candytron_final_064.csl NODEWERK_CHECKOUT`
(pinned `99750104` or the same donor bytes). The check regenerates
the exact editable graph, exercises the public CLI, verifies FHD,
QHD and UHD local **structural plans** only, and lowers only FHD:
28 roles, 2 raster material draws, 58,254 B HLSL. This is not a GPU
run, native/UHD package build, CI run or full-master link.

[scene]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2645-L2765
[layers]: ../blau-raum-fx1-layers/README.md

Farbrausch author data is [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
No original source project files are included.
