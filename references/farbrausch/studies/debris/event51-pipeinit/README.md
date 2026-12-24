# Debris Event 51: original cropped pipeinit camera and opaque city layer

A bounded standalone editable source increment for #412. Adapted from
fr-041 Debris by theunitedstatesofamerica/fiver2 and Farbrausch, [pinned
visual author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
assets, music, executables, video or rendered frames redistributed.

Both pinned author visual files agree on the sole active Event51
source [384,408), absolute canonical [5640778,5993326), 352548 selected
ticks, original phase 0 to .75. Root 8828 → viewport 8823 → Mode35
Shaker 8813 → spline 8810: five active source Euler/zoom keys, actual
nonzero XY rotation shake, source 2:1 aperture, .125/4096 near/far.
Full 470064-tick carrier and selected local [0,352548) preserve the
original key neighbors and interpolation; no reset at .75. All selected
integer ticks compare to original 16.16 source phase to 2.146e-6.

The two original closed Brown House occurrences
8738 → 8727 → 8720 and 8738 → 8730 → 8721 load 14405 and its 14397
→ 14393 → 15230 → 15220 branch. The second occurrence uses actual
.75-turn yaw followed by its own (-32.625,24,24) origin, rather than a
duplicate of the first (+109,0,+132.5). The actual 46.5 X and -32 Z donor
offset, vertical source repeats, and floor/roof offsets survive.
The 52 authentic closed box occurrences retain source material ownership
and UV-only spatial identity; original textures and original material
shaders are not claimed. A separate static original street 8729
→ 13497 contains four finite one-sided road receivers, not thin solid
proxy walls. Source point 8746 and ambient 8752 provide a matte Common
adaptation. Actual current stock CLI validates 28 nodes. Independent
source-world comparison of all 52 stock center matrices at tick zero
is within 3.331e-16 world units; six actual CPU FHD witnesses hit the
city walls at start/end and all six miss if only the two Brown House
occurrences are removed. Studio exact parameter edit, Undo, save and
reopen roundtrip passes. Actual stock cropped source link succeeds on
FHD/QHD/UHD for CSMain, FilmPrepare and FilmRefit, 9248 B prepare
scratch and 13 frame operations each.

**Not a master splice.** The central original crawler 8809 → 8798
→ 8309, its moving hierarchical mechanisms and lamp, other city
buildings/sky/pipe and source textures remain absent. The midpoint
center ray misses; this is intentionally a bounded detached city
layer, not a reconstruction of the complete frame or a new linked
beat-credit claim. No Windows native/DXIL, display/RTX, whole-film
link, fidelity or final acceptance is implied.

Reproduce with the two authorized visual author projects held locally:
```sh
study=references/farbrausch/studies/debris/event51-pipeinit
python -B "$study/source.py" --repo "$PWD" --inputs /path/to/visual-projects --out /tmp/scene-51.nwgraph
cmp "$study/pipeinit-51.nwgraph" /tmp/scene-51.nwgraph
python -B "$study/check.py" --repo "$PWD" --inputs /path/to/visual-projects --graph "$study/pipeinit-51.nwgraph"
python -B tools/nodewerkc.py validate "$study/pipeinit-51.nwgraph"
```
