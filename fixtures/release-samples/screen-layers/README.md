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

For a separate native functional check from an SDK Windows checkout, use the
stock `nodewerk-studio-preview.exe` reader, the sealed sample player, and the
independently verified SHA-256 of **both** the EXE and its embedded NWP
(not the outer ZIP):

    python tools/screen_layer_rgba_proof.py --reader <nodewerk-studio-preview.exe> --player <screen-layers.exe> --exe-sha256 <EXE-digest> --package-sha256 <NWP-digest> --require-warp

The sample EXE is treated as data only. Its exact embedded program is bound
to the five cue clocks, the scheduled Prepare/Refit/CSMain/Compose programs
and per-cue scene SRVs before readback. Two bounded sessions render ten
Common frames. The check compares actual RGBA32F from 12 pixels per frame at
two local ticks, on both sides of both coverage edges, against **native stock
RGB** and independent signed-key math. It checks the reversed layer order,
nonzero child offset, opaque sampled alpha, and byte-identical full-frame
re-entry after a different prior image. The combined material/layer cue
must preserve the layered background and visibly alter the plaster.
This is a manual source-owned optional probe, not a workflow route or a
substitute for independent archive qualification. It does not claim
explicit poisoned UAV initialization, GPU depth, physical RTX performance
or whole-image parity with any production demo.
