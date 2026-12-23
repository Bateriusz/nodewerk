# Sprung room: light rig at one late source tick

Open `late-rig.nwgraph` in Nodewerk Studio. It contains one editable
sample, master tick **8,911,503** (48 kHz), not the full [344,410)-beat cut.
The [original Sprung callback][callback] evaluates Label 22's Spline 100
at Q16 phase **64,000**; the [rig and viewport][scene] have two directional
and two point lights and a fixed camera. The two directions and both
positions inherit the same rigid rotation as the room, once. No light
follows the camera. The camera, room meshes, materials and light properties
other than direction/position are reused from the [moving room study][room].
Its lights are frozen at entry; this graph changes that for the single
late sample. The original terminal Label 9 / Spline 103 ADD is evaluated
at that same phase before the graph is reduced to one tick.

The optional CPU check finds the nearest front-facing room triangle
at (840.5, 390.5) on the 1024-square logical viewport, depth **2.765138**.
On that triangle the last point light's interpolated Lambert weight is
**0.018560** with the correct late position versus **0.833884** with the
frozen entry position. Only the light rig changes in that comparison.
These are geometric and lighting checks, not rendered pixel comparisons.

From the repository root, using the original CSL at the pinned revision:

```sh
S=references/farbrausch/studies/candytron/sprung-room-late-rig
python "$S/derive_rig.py" /path/to/candytron_final_064.csl
python tools/nodewerkc.py validate "$S/late-rig.nwgraph"
python "$S/check_lighting.py"
```

The room materials remain the existing adaptation. The performer and
intermediate effect chain are omitted; the same zero-gain secondary branch
remains. This is not a new playable interval, a master link, motion or
full-shot fidelity, and it contains no audio or imported frames. There is
no claim about native playback, RTX, or historical driver precision.

Original Candytron data by Farbrausch, [CC BY 3.0][license].
The [preceding study][room] describes the retained adaptation.

[room]: ../sprung-room/
[callback]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4397-L4408
[scene]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1935-L1964
[license]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE
