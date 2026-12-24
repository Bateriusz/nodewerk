# Event50 viewport 979, independent editable camera operand

Scope: #414 moving camera only, not a linked .nwgraph, images, synthesized
city, new master ticks, historical renderer parity or release config claim.
The input .k V13 at SHA abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48
contains Event50 at bytes [243992,244108), SHA
85f67ff43b254774c917a5416bf0a5f62c53f8afe02b26e64bd7f21738d34878.
At its relative end: StartInterval .5, EndInterval 0. Word 7 at byte
244016 is editor line, not flags. Runtime flags are serialized in V14 only;
see werkkzeug3/werkkzeug.cpp:5919-5943, kdoc.cpp:1625-1640 and :696-708.
Affected interval [288,320) at 138 BPM is [6010435,6678261) at 48 kHz.
The terminal guard repeats the last actual sample, not the next event.

The exact 26-box programs of 979 and 980 are byte-identical:
121996+128 to 123060 and 123060+128 to 124124, SHA
cd0b6d4dca204fcdffa1f560da8d1a15ac122f40b8b856bacf1ef37bb234e6b0.
The X/Y/Z position and Euler rotation sample camPos/Rot9c at the reversed HALF
interval, not Event36's forward full interval. Absolute beat 15 still controls
the two echo2 phases and stompecho; event-local register 0 scales the latter.
SRT authored source uses no roll. Source zoom .6399999857 each, source near/far
.125/4096, gray clear flags3 retained as metadata. The 2:1 offscreen model
uses y angular scale 2*zoom after the env aspect step (genoverlay.cpp:1068),
center zero and aperture 512x256; the ordinary authored field preserves a
1/16 world-unit conversion. No direct-screen 16:9 bar/subtract layers are
applied. FOV/size are model values under specified 2:1 tool context, not proof
of archived display state, lens depth or pixels.

Camera JSON is an editable v1 camera section and exact source-receipt
sidecar. Stock nw13_scene parser/TypedTrack checked both tracks and all 667,827
integer ticks; independent Hermite-from-keys path compared position/direction
(results in viewport979-final-evidence.json). Stock full scene could not be
admitted specifically as Event50: original 979 city geometry/pipes/particles/
materials are not completed. Do not mix in master 980 inspection geometry as
a replacement, backfill texture bytes, or admit any FrameColor family here.

Replay: put exact originals in a path at depth at least six (e.g.,
inputs/references/studies/theta/visual below any absolute working path).
Run `python3 -B viewport979_camera.py INPUTS NEW_OUTPUT.json`.
Input SHA/fnames in viewport979_camera.py. At Bateriusz/nodewerk commit
d32c229c618f95921598d54c14d6472275110205, use source_camera.py and source_pose.py
in references/farbrausch/studies/theta/visual, and nw06_retained_scalar_curve.py
and nw13_scene.py in tools/. Put all four in that one INPUTS directory with
theta_final.k from farbrausch/fr_public/8c8f82c2ae01133370e649bbc05916e7aceecadd
werkkzeug3/data/theta/theta_final.k. The archive includes no pinned originals.
See FRAMECOLOR-DP3-DESIGN.md for separate operator design request; no production
code or shared files changed. No Graph/CI/GPU/physical run.
