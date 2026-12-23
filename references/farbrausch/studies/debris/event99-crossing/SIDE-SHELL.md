# Debris Event 99 — independent side-shell witness

Original root chain `7588 → 7574 → 7561 → 14315 → 14314 → 14275 → 14274 → 14250 → 15242 → 15240`: the selected source roof/side panels 15217, 15207, 15205 and two occurrences of 15170 use the exact full Cube closed-face mask15. Original outer and local rotations are each +.25 turns, and source repeat 15228 translates along X by +48 before the outer turn. Applied whole-chain source translation `(122,.125,-62)` then the ordinary reflected-X /32 chart. Material ownership 31501/11884 is explicit; matte adaptations are used, not source bitmap reconstruction. Earlier published selected leaf, camera, road and Post134 remain unchanged. Closed side pieces are visible in three independent original-camera FHD crops against the 45-piece reference with the same camera/light state. Actual link checks the new leaf's three source roles only. No master/clock, original masked openings/bevels/lofts, HLSL package, DXIL, GPU, physical test or visual parity claim.

Reference: the 45-piece `perimeter.nwgraph`. To regenerate the independent leaf and proof from the repository root:

```sh
study=references/farbrausch/studies/debris/event99-crossing
python "$study/source.py" --repo "$PWD" --inputs /path/to/authorized-local-source-directory --perimeter --side-shell --out /tmp/nodewerk-event99-side-shell.nwgraph
cmp "$study/side-shell.nwgraph" /tmp/nodewerk-event99-side-shell.nwgraph
PYTHONPATH="$PWD/tools" python "$study/side-shell-check.py" "$study/side-shell.nwgraph" "$study/perimeter.nwgraph"
```
