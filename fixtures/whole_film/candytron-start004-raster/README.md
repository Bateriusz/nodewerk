# Candytron start004 projection — nonrelease source fixture

This editable fixture exercises the optional v1 X translation track on the
second raster pass only. It reuses the attributed Bunt procedural room mesh
and two texture recipes, source-selected start004 room transforms, and the
unchanged start004 Spline 11 layer. The camera and point-only lighting are a
room witness, not restoration of the actor, original lighting, font, effects,
soundtrack or shot. The reference is Farbrausch fr_public commit
8c8f82c2ae01133370e649bbc05916e7aceecadd, `genthree/data/candytron_final_064.csl`;
see `samples/candytron/SOURCE-MAP.md` for attribution and source boundaries.

The test stages a disposable same-directory companion film from the exact
authority manifest and replaces only clip_02, clip_08 and clip_11 production
references. It never modifies or enrolls a production sample. A separate
neutral gap control leaves the middle track window unassigned.

Run `python -m pytest -q tests/test_nw06_start004_projection.py`. The checks
cover editable admission and round-trip, generated shader roles and clock
wiring, arithmetic and independent reference controls. They do not produce
DXIL or observe rendered, pre-wrap UV, Windows, GPU, or physical results.
