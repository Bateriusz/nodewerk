# Debris Event 83 — authentic selected static opaque layer and cropped camera

A source increment for #412. The initial detached receipts remain scoped;
the current 47-object source is selected in the 29-cut experiment master
for local [0,235032). No engine change or fidelity promotion. Source: both pinned v14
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
Omitted from this initial historical scope: the town under 5777/5778, independently animated sun
flare 5781, sky 5412, actual m.noise.02 and source textures and material
response. No artificial replacement layers.

The original first increment stock CLI validate reports 20 nodes and no diagnostics. Actual FHD
CPU first and middle probes see house_19625 at depths 6.34912824 and 6.32549238;
both miss when the house is removed. Final selected tick 235031 sees the
retained road at 12.84927891 identically with or without the house. The
full-phase endpoint camera direction is distinct, and letterbox negative
control passes. Portable linked cropped source lowering emits CSMain,
FilmPrepare and FilmRefit at each FHD/QHD/UHD extent, 2032 B prepared scratch
and 13 frame operations. No DXIL, native/RTX, full-film link, Studio lifecycle,
final review, or delivery claim. Never select the unneeded remainder in the master. The first detached receipt
is historical; the separate whole-master source link binds only the selected half.

Reproduce with the two original authorized visual source projects held locally:
```sh
study=references/farbrausch/studies/debris/event83-noise
python -B "$study/source.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-83.nwgraph
cmp "$study/noise-83.nwgraph" /tmp/scene-83.nwgraph
python -B "$study/source.py" --original --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-83-original.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph /tmp/scene-83-original.nwgraph
python -B "$study/check_cluster.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/noise-83.nwgraph"
python -B tools/nodewerkc.py validate "$study/noise-83.nwgraph"
```

## Distinct Event83 source cluster increment

The existing MS01/MS02/MS03/MS05 donor tree rooted at source 5610 is shared
with Event82, but Event83's actual hierarchy 5782 → 5778 → 5769 → 5762 →
5754 → 5614 → 5610 adds the authored outer translation (-11.25,0,-12.375)
to the independently verified inner (12,0,56) offset. Both authorized visual
projects rederive the donor and its exact boxes, rotations and repetitions via
the existing checked source reader. The prior graph is reproduced byte-for-byte
with `--original`; the new candidate adds 35 actual closed opaque occurrences
(47 total) with its own ambient/matte treatment. Neither previous geometry,
camera, clock nor source-production controls change. Source geometry only,
no texture or source transparency claim. Remaining 5777 group, sunflare, sky,
noise and material response remain unimplemented. This is incomplete visual
fidelity, not a blocker to the bounded authentic cut under stock admission.

The applicable stock CLI now validates 66 nodes. Six actual FHD frame-oracle
rays across the selected interval hit the added cluster (depth range
1.94941144–2.95463880), each a miss on the historical exact graph. In a stock
GraphEditorSession, moving the actual `cluster_ms03_18695_0` owner changes its
semantic digest, Save preserves it, Undo restores the original digest, and
reopening the scratch save preserves the exact edited scene JSON. This is
actual portable Studio authoring lifecycle, not GPU preview or export.
Cropped links at FHD/QHD/UHD still emit three roles, 7776 B scratch and 13
frame ops. `cluster-receipt.json` records this separate evidence, while
`receipt.json` retains the historical first-layer result without rewriting it.
