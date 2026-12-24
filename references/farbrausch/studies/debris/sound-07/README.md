# Debris • Sound 07: Southcentral wall and roof slice

Open `sound-07.nwgraph` in Nodewerk Studio. This is the first 16 beats of
an editable opaque-world study of the original Event 57 camera, not a
complete frame reconstruction or an edit to the shipped montage.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2), from the [pinned author projects][upstream]
under [CC BY 3.0 Unported][license]. See [original release credits][credits].
No original project, shader, bitmap, font, video, executable or soundtrack
is copied into this graph.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/

## Event, lens and aperture

Both pinned version-14 author files (`debris_9241.k` Git blob
`c325456c7fd64acc471aae210107ad9aaa168f01`, `debris_9241_c.k`
`8d1b57b9aa7469464fd70a02102df126871fd39a`) agree. Selected timeline row
57 is root-reachable from the original `root` 666, lane 1, interval
[96,128), normalized camera track [0,1]. It forwards 1156 → Viewport 1145
→ Shaker 1137 → BlobSpline 1109. The 136-byte spline SHA-256 is
`a3c4903a0e4170d6a478de009bad170dac5895cf1b93a1b01ec335cd2d3acb6d`.
The header is count 2, version 3, editor Select 1 and **Mode 0** (Euler);
confusing Select with Mode gives an incorrect fixed-target camera. The two
source eyes are (−23.87415886,32.83708572,9.02564430) and
(−23.38255882,32.44991684,9.75367641); pitch turns .055→.05,
yaw .09452491254 and roll 0. Zoom increases 1→1.125. The original mode-35
Shaker uses Perlin coordinates (3.125u,3.125u,0) and .016-radian local
amplitude on X/Y, without translation or a separate time event.
The graph retains the stock 2:1 aperture, .125/4096 near/far in source units
and the 1/32 reflected-X chart `(−x,y,z)/32`. The second stock modifier
slot is zero. This uses the ordinary Hermite/Euler/zoom path, without
claiming legacy SSE or raster bit parity.

The child camera owns the full **470065-tick** domain. The detached
composition selects only local **[0,235032)**, at master
**[1410195,1645227)**, using the original 1687-sample/44.1 kHz Buzz
eighth-beat clock and 48 kHz presentation clock. Beat 128 is tick 1880260:
assigning duration 235032 to the actual camera would wrongly speed up
its lens and shake. The check compares converted phase to the integer
Buzz clock throughout the trimmed interval (maximum difference below
1.8e−6 in normalized phase). These are two original continuous camera
keys, not a copy of Event 52. Row 45 at beat 112 does not share the
selected bare-root export closure; this slice makes no claim after beat
112, regardless.

## Actual geometry under this camera

Scene 1128 independently reaches Load 1112 → Store 1424 → 1423. The four
noncasting tiles come from 1419 → street 13497, with source Y=0, not from
the different Event 52 street transform. Each selected 256-unit square
has a single finite upward face, rather than a slab blocking other rays.

The distinct Southcentral house follows 1421 (+72 Z) → 1416 → store 325
→ 324 → 320 (+12 X,+.125 Y) → 301 → store 19116 → 19079 → 19063 →
store 19236 → 19234 → 19214 (−5 X,+3 Z) → 19182 → store 19927 →
19922 → 19915. Its origin is **(7,.125,75)** before the mesh parts.

- Opaque branch 19903 binds concrete owner 31512; it reaches one-cell
  roof primitives **19853/19860**.
- Opaque branch 19904 binds brick owner 11921; it reaches one-cell walls
  **19856/19859/19857/19858**. Both branches' later transforms are UV0
  to UV0 (5→5), not geometry.
- The six are actual original cuboid primitives, not carrier boxes for
  missing geometry. Their flag 4 controls bottom-vs-centered origins:
  roof 19860 (11) is centered while the others (15) add half-height.

The selected source ambient/light branch is 1102 (−48 Z) → 1060 (−24 X)
→ 1018 (+.125 Y) → 972 → ambient 949 and two point lights 948/950,
keeping their source positions, colors, intensity/range and distinct
casting roles. Common uses flat editable approximations for concrete
and brick. The source walls' separate patterned and secondary passes,
other city geometry and the original source Post 10474
continue to be omitted. Clear pixels are not an original sky match.

The sound-cube route reaches **Explode 1307** under 1070; this is not
the earlier direction cube or credits box. Separate driven credits
1077/1095/1096 reach parent clocks 1053/1052/1054. None of those inputs
is replaced by a static or overlay proxy in this fragment.

## Qualification and proposed placement (not applied)

Run `python references/farbrausch/studies/debris/sound-07/check.py`.
At the opening FHD pixel (1648,346), wall 19856 replaces street
(depth .5653 versus 6.8827); roof 19853 fills clear at (712,314).
At local 117516, (496,250) sees wall 19857; removing only Shaker restores
clear. At 235031, roof 19860 owns (712,250) at depth 1.3175, whereas
incorrectly shortening the full camera normalization shows wall
19859 at depth 1.4402. Removing the opaque branch or its real +72 Z
placement removes these selected foreground contributions. The tests
include the actual one-tick cut, three independent stock render extents
and Studio Save/reopen/Undo. They are structural lowering and sparse CPU
controls only, not Windows/DXIL/device or released-film likeness proof.

The existing shipped **study montage** cuts from Event 55 to beat 784
at presentation tick 940130. A future admitted insertion would put Event
52 [940130,1410195) then this cropped Event 57 [1410195,1645227) before
the later village montage. The remaining original gap would be [112,784).
No earlier cue, original child clock or late Glare recipe is edited here;
adding both studies would move the unchanged later presentation
positions by 705097 ticks, requiring separate allowance for associated
score and same-shot interval rebasing. Original early post 10474 already
runs from beat 32, so it must not be reset at 96 or replaced by the late
Glare. No master splice should follow from this isolated qualification.
