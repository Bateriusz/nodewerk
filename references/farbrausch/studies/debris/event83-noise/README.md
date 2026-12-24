# Debris Event 83 — authentic selected static opaque layer and cropped camera

A **detached** source increment for #412. No shipping master or engine changes;
no source timeline coverage or fidelity promotion. Source: both pinned v14
author project files at [farbrausch/fr_public](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Visuals and
direction by theunitedstatesofamerica/fiver2 and Farbrausch. Neither source
file, original audio, footage nor rendered frame is redistributed.

Event 83 alone is enabled in [560,576). The absolute canonical 48 kHz interval
is [8226134,8461166), 235032 presentation ticks, original normalized phase
[0,0.5). The actual seven Euler/zoom keys at source store 5461, viewport
5452 and spline 5434 are retained in a full 470064-tick V3 camera carrier.
Only local [0,235032) is selected in the portable link. The carrier remainder
is not part of this event and must not be presented as the authored cut.
This preserves the original post-half tangent support; no truncation of the
neighboring spline key or phase reset. There is no source shake: the two
required stock layer controls are identities. All selected source ticks were
compared with normalized stock timing, max phase difference 2.17556954e-6,
not bit-identical Buzz or visual fidelity.

Selected geometry is the eight original opaque cuboids of the distinct
5775 / 5764 / 5757 house occurrence at source (120,0,-12), scale 1.25, with
full XZ center including original overlay siblings, and the four finite road
receivers via 5779 / 5770 / 13497. The authentic ambient 5383 and point
5382 (actual -24 source X chart) are admitted; only a matte approximation
of materials is claimed. This is not the reused Event82 placement.
Omitted: the rest of the town under 5777/5778, independently animated sun
flare 5781, sky 5412, actual m.noise.02 and source textures and material
response. No artificial replacement layers.

Actual stock CLI validate reports 20 nodes and no diagnostics. Actual FHD
CPU first and middle probes see house_19625 at depths 6.34912824 and 6.32549238;
both miss when the house is removed. Final selected tick 235031 sees the
retained road at 12.84927891 identically with or without the house. The
full-phase endpoint camera direction is distinct, and letterbox negative
control passes. Portable linked cropped source lowering emits CSMain,
FilmPrepare and FilmRefit at each FHD/QHD/UHD extent, 2032 B prepared scratch
and 13 frame operations. No DXIL, native/RTX, full-film link, Studio lifecycle,
final review, or delivery claim. Do not select this carrier as master until
coordinator review and all outstanding source/scene gates are resolved.

Reproduce with the two original authorized visual source projects held locally:
```sh
study=references/farbrausch/studies/debris/event83-noise
python -B "$study/source.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-83.nwgraph
cmp "$study/noise-83.nwgraph" /tmp/scene-83.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/noise-83.nwgraph"
python -B tools/nodewerkc.py validate "$study/noise-83.nwgraph"
```
