# Screen-layer v1 independent qualification fixture

Original neutral graph controls derived from the repository-owned solid-surface witness. No external media. The five 2400-tick cues share geometry, camera and lighting: stock, ordered keyed multiply/add, reversed order, co-opted solid_surface v1 and an independently selected repeat at child local_start 600. The authored clip duration is 3000 ticks. The stock bloom and tone stages are identical in all children; the global title remains a later compositor. The same fixture score ends at 12000 ticks.

The existing release-sample lane exports one FHD executable. Independent delivery must select and replay each of the four demanded CSMain slots, not the stock primary. Actual same-scene producer bytes and negative substituted programs are checked from that delivered artifact. The portable tests exercise editable source lowering and CPU RGB/depth separately. These checks do not claim physical RTX timing, Candytron fidelity, or original-image equivalence.

To reproduce the reversible Studio edit with the standard offline compiler:
`python tools/screen_layer_edit_proof.py --dxc <pinned-dxc.exe>` from the repository root.
This runs actual Studio and CLI NWP exports before, after, and after restoring one signed
red channel key in the linked child. Both cue occurrences must change (shader slots 4
and 13); the other programs, scene tables, timeline, title and score must not. The
restored NWP must match the initial bytes. For a non-shipping Linux DXC development
comparison only, pass `--development`. Neither mode is a live RGBA readback.
