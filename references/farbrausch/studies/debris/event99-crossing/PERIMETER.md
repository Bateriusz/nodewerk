# Event 99 — 15 closed perimeter walls (detached source study)

Exact current detached leaf and original source camera retained. Original Brown House expansion `7585 → 7575 → 7562 → 14405 → 14404 → 14401 → 14394 → 14376 → 15403 → 15402 → 15401` has 15 source-authored closed (mask15) walls, source material 12050 and UV-only transforms. Their position combines source offsets (−2.5,0,51), (116,.125,0), (0,0,−21) before the ordinary reflected-X /32 chart; no added caps, arbitrary walls, UV displacement, or removed earlier geometry. Material 12050 uses the same clearly labeled matte approximation as prior Debris studies, not the original texture. Only the closed wall geometry is admitted: mask5 alpha fencing and 15400/15369 repeat veneer remain missing. Earlier scene/camera/two Points/road, score, Glare, master times and all engine paths unchanged. Seven actual CPU FHD rays see the added walls with existing Brown House and road still present; the earlier exact detached graph misses at the same pixels. A single FHD leaf structural check qualifies the three source shader roles, not DXIL, physical playback, or whole master. No timeline or assembly claim.

Reproduce without modifying the existing detached Glare study (earlier `crossing.nwgraph` remains byte-identical):

```sh
study=references/farbrausch/studies/debris/event99-crossing
python "$study/source.py" --repo "$PWD" --inputs /path/to/authorized-local-source-directory --perimeter --out /tmp/nodewerk-event99-perimeter.nwgraph
cmp "$study/perimeter.nwgraph" /tmp/nodewerk-event99-perimeter.nwgraph
PYTHONPATH="$PWD/tools" python "$study/perimeter-check.py" "$study/perimeter.nwgraph" "$study/crossing.nwgraph"
```
