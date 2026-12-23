# Debris Event 99 — crossing study

This standalone silent study selects original camera `cam.crossing.01` and scene layers rather than filling the missing master time with generic scenery. The source interval is `[224,240)` beats, or `[3290454,3525486)` at 48 kHz; the detached leaf starts at zero and lasts 235,032 ticks. The two pinned source `.k` revisions agree on the camera route `7339 → 7335 → 7314 → 7308`, three uncropped keys, original Mode35, independent original Post134, and all selected geometric inputs. Stock layered zoom uses a no-motion second slot for compatibility and normalized binary32 sampling, not exact original integer phase at every tick.

The 26 closed pieces from the source Brown House and four finite road tiles retain the selected source placements. The selected brick/roof material and road are matte approximations, not recovered source texture. The source camera, two local points, ambient contribution, original viewport clear color, and sole selected point-shadow role are represented. An actual FHD CPU pixel samples the Brown House at seven camera times, including the first and final playback tick; the same ray misses in the road-only control.

The source links as a detached one-cue FHD sequence with the original Glare `134:10452 → 10448 → 10444 → 10441` and its own complete half-open interval. Its original pass, threshold, tint, radii, gains, and smoothing are retained. The final receipt shows role/source linking only, no DXIL or GPU execution. The existing master still has zero new ticks: its separate late Glare interval cannot also select this disjoint cue with the current one-interval format. The original full sky, several building groups, curved structure, particles, and textures still need work. This is not visual parity or a master cue.

Reproduce from the repository root with the two original source files held locally (none are redistributed):

```sh
study=references/farbrausch/studies/debris/event99-crossing
python "$study/source.py" --repo "$PWD" --inputs /path/to/authorized-local-source-directory --out /tmp/nodewerk-event99.nwgraph
cmp "$study/crossing.nwgraph" /tmp/nodewerk-event99.nwgraph
PYTHONPATH="$PWD/tools" python "$study/check.py" "$study/crossing.nwgraph"
```
