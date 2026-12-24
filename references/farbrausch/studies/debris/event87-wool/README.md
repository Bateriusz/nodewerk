# Debris Event87 — source cropped camera and rotating/rising opaque environment

A bounded editable source increment for #412. Original fr-041 Debris by
theunitedstatesofamerica/fiver2 and Farbrausch, [pinned visual author
projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original assets,
audio, executables, movie or rendered frames redistributed.

Both pinned source files reproduce the sole selected Event87 viewport
[600,620), absolute canonical 48 kHz interval [8813715,9107505),
293790 ticks and original normalized source phase 0.1→1. Source store
1940 → viewport 1933 → Shaker 1927 (Mode35) → Euler/zoom spline 1914
has six real keys and nonzero original XY local shake. The full stock V3
carrier uses 326433 ticks, selected local [32643,326433); the unneeded
first portion is not a cut. This preserves the source key neighbors and
camera phase, rather than resetting it. The source spline is mode 0
with zero Uniform, Tension and Continuity; the selection index is editor
metadata, not a phase. Compared all 293790 selected ticks: maximum
normalized phase error 3.27825546e-6.

The selected moving source branch 1909 → 1895 → 1879 → 1877 → 2239
contains the original eight closed house cuboids and sixteen original
posts also used by a different Wooler event. Here they use the actual
distinct parent: source VM loads event phase, multiplies by
0.19999998807907104 and 120, then writes Y rotation (offset 3, mask 2)
and Y translation (offset 6, mask 2). Child 1895 applies Y yaw
-0.07000000774860382 and Y offset -56. Positions of the real first post
anchor and actual source Points 1863/1864 are represented by 65 uniform
stock linear track samples plus the first selected tick, without dummy
geometry. The selected house/post children retain original source
placement/center/material ownership. Source row-vector Y angle is reflected
in the stock chart, consistent with the [author Euler matrix](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L2692-L2735).
The two independently sourced lights move with the same parent; one actual
point caster. Matte material response only.

Actual all-selected-tick motion comparison against integer source phase:
maximum rotation error 0.000234466 degrees; anchor and light position
errors 8.31e-5, 8.59e-5, 1.155e-4 world units, without claiming native
x87 or displayed-pixel equivalence. Actual stock world matrices for all
24 owners at first/middle/last selected ticks agree with independently
derived original centers within 5.6874e-5 world units. The authored
scene bounds encompass the stock conservative swept rotation bounds;
no engine/global cap changed. Stock CLI validates 20 nodes without
diagnostics. Actual FHD start/mid/end viewport ray positives include
three mid/end house hits that miss if the scene and lights are frozen
at the first selected pose. Stock EditorSession editing the actual
anchor's terminal position key, save, Undo and reopen preserves the
exact edited scene and restores original semantics. Actual portable
cropped source lowering in FHD/QHD/UHD emits CSMain, FilmPrepare and
FilmRefit, 4032 B prepare scratch and 13 frame operations each; actual
select_cue [0,293790,32643] for the isolated presentation. No GPU
preview, DXIL, native/RTX, whole-master link, release or final acceptance.

The separate tilted highway/bridge assembly 1910, alternate scene
1867, moving particle path 1871, road and other source textures and
materials remain unimplemented; no source-scale or original pixel
fidelity claim. There is no independent global post in this source
window. The bounded source crop is selected in the experiment master at presentation
[3525486,3819276). Separate actual connected composition and scoped link
evidence is recorded in its master-admission receipt. No new full-film
whole-source link or visible playback claim is made by this insertion.

Reproduce with the two authorized visual author projects held locally:
```sh
study=references/farbrausch/studies/debris/event87-wool
python -B "$study/source.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-87.nwgraph
cmp "$study/wool-87.nwgraph" /tmp/scene-87.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/wool-87.nwgraph"
python -B tools/nodewerkc.py validate "$study/wool-87.nwgraph"
```
